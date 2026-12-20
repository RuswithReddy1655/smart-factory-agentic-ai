"""Orchestration Agent: coordinates factory agents, safety gating, and human approvals."""

from __future__ import annotations

from backend.agents.decision_agent import DecisionAgent
from backend.agents.monitoring_agent import MonitoringAgent
from backend.agents.predictive_agent import PredictiveAgent
from backend.database import Database
from backend.models import (
    ActionStatus,
    AIInsight,
    AIInsightStatus,
    AuditLogEntry,
    Decision,
    ExecutionResult,
    OrchestrationResult,
    SensorReading,
    SeverityLevel,
    WorkflowSyncStatus,
    utc_now,
)
from backend.services.nvidia_service import NvidiaMaintenanceService


class ActionNotFoundError(LookupError):
    """Raised when an action_id does not exist in storage."""


class InvalidActionStateError(ValueError):
    """Raised when trying to approve or reject an action that is not pending approval."""


class OrchestrationAgent:
    """Coordinates Monitoring, Predictive, Decision, and safe Execution lifecycle."""

    def __init__(
        self,
        db: Database,
        monitoring_agent: MonitoringAgent | None = None,
        predictive_agent: PredictiveAgent | None = None,
        decision_agent: DecisionAgent | None = None,
        nvidia_service: NvidiaMaintenanceService | None = None,
    ) -> None:
        self.db = db
        self.monitoring_agent = monitoring_agent or MonitoringAgent()
        self.predictive_agent = predictive_agent or PredictiveAgent()
        self.decision_agent = decision_agent or DecisionAgent()
        self.nvidia_service = nvidia_service

    def run_pipeline(
        self,
        reading: SensorReading,
        persist_reading: bool = True,
        include_ai_insights: bool | None = None,
        trigger_id: str | None = None,
    ) -> OrchestrationResult:
        """Execute all agents for a sensor reading and enforce approval gating.

        Args:
            reading: The SensorReading to evaluate.
            persist_reading: Set to False if the reading is already stored in SQLite.
            include_ai_insights: Optional override for advisory NVIDIA Nemotron analysis.
                When None, runs automatically only for warning/critical readings.
            trigger_id: Optional correlation ID from n8n / POST /workflow/trigger.

        Returns:
            Full OrchestrationResult containing outputs from every stage.
        """
        if persist_reading:
            self.db.save_sensor_reading(reading)

        anomaly_report = self.monitoring_agent.analyze(reading)
        self.db.save_anomaly_report(anomaly_report)

        risk_assessment = self.predictive_agent.assess(reading, anomaly_report)
        self.db.save_risk_assessment(risk_assessment)

        decision = self.decision_agent.decide(anomaly_report, risk_assessment)
        self.db.save_decision(decision)

        # Safety invariant: compute and persist execution/approval gate BEFORE calling AI.
        execution = self._handle_execution(decision, trigger_id=trigger_id)
        self.db.save_execution(execution)

        if decision.requires_approval:
            self.db.upsert_workflow_approval(
                action_id=decision.action_id,
                trigger_id=trigger_id,
                workflow_sync_status=WorkflowSyncStatus.UNLINKED,
            )

        ai_insight = self._run_advisory_ai(
            reading=reading,
            anomaly_report=anomaly_report,
            risk_assessment=risk_assessment,
            decision=decision,
            include_ai_insights=include_ai_insights,
        )
        if ai_insight is not None:
            ai_insight = self.db.save_ai_insight(ai_insight)

        audit_details = {
            "reading_id": reading.reading_id,
            "anomaly_status": anomaly_report.status.value,
            "risk_score": risk_assessment.risk_score,
            "risk_level": risk_assessment.risk_level.value,
            "decision_type": decision.decision_type.value,
            "requires_approval": decision.requires_approval,
            "execution_status": execution.status.value,
            "executed": execution.executed,
        }
        if trigger_id is not None:
            audit_details["trigger_id"] = trigger_id
        if ai_insight is not None:
            audit_details["ai_insight"] = {
                "source": ai_insight.source,
                "status": ai_insight.status.value,
                "model": ai_insight.model,
                "available": ai_insight.available,
                "error_summary": ai_insight.error_summary,
            }

        self.db.save_audit_log(
            AuditLogEntry(
                event_type="orchestration_run",
                machine_id=reading.machine_id,
                action_id=decision.action_id,
                details=audit_details,
            )
        )

        return OrchestrationResult(
            trigger_id=trigger_id,
            reading=reading,
            anomaly_report=anomaly_report,
            risk_assessment=risk_assessment,
            decision=decision,
            execution=execution,
            ai_insight=ai_insight,
        )

    def _run_advisory_ai(
        self,
        *,
        reading: SensorReading,
        anomaly_report,
        risk_assessment,
        decision: Decision,
        include_ai_insights: bool | None,
    ) -> AIInsight | None:
        """Run optional advisory AI enrichment without affecting risk or execution."""
        if self.nvidia_service is None:
            return None

        relation_ids = {
            "reading_id": reading.reading_id,
            "report_id": anomaly_report.report_id,
            "assessment_id": risk_assessment.assessment_id,
            "action_id": decision.action_id,
            "machine_id": reading.machine_id,
        }

        if include_ai_insights is False:
            return AIInsight(
                **relation_ids,
                source="rule_based_fallback",
                status=AIInsightStatus.DISABLED,
                model=self.nvidia_service.config.model,
                available=False,
                confidence_note="AI enrichment skipped by caller request (include_ai_insights=false).",
            )

        if include_ai_insights is None and anomaly_report.status == SeverityLevel.NORMAL:
            return AIInsight(
                **relation_ids,
                source="rule_based_fallback",
                status=AIInsightStatus.SKIPPED_NORMAL,
                model=self.nvidia_service.config.model,
                available=False,
                confidence_note=(
                    "Normal reading — NVIDIA AI call skipped automatically to conserve quota. "
                    "Pass include_ai_insights=true to force analysis."
                ),
            )

        insight = self.nvidia_service.generate_insight(
            reading=reading,
            anomaly_report=anomaly_report,
            risk_assessment=risk_assessment,
        )
        return insight.model_copy(update=relation_ids)

    def _handle_execution(
        self, decision: Decision, trigger_id: str | None = None
    ) -> ExecutionResult:
        """Never execute critical/approval-gated actions automatically."""
        now = utc_now()

        if decision.requires_approval:
            return ExecutionResult(
                action_id=decision.action_id,
                machine_id=decision.machine_id,
                decision_type=decision.decision_type,
                recommended_action=decision.recommended_action,
                priority=decision.priority,
                requires_approval=True,
                status=ActionStatus.PENDING_APPROVAL,
                executed=False,
                message=(
                    f"Action '{decision.action_id}' requires human approval before execution. "
                    "No critical command was executed."
                ),
                created_at=now,
                trigger_id=trigger_id,
            )

        return ExecutionResult(
            action_id=decision.action_id,
            machine_id=decision.machine_id,
            decision_type=decision.decision_type,
            recommended_action=decision.recommended_action,
            priority=decision.priority,
            requires_approval=False,
            status=ActionStatus.EXECUTED,
            executed=True,
            message=f"Auto-executed safe action: {decision.recommended_action}.",
            created_at=now,
            executed_at=now,
            trigger_id=trigger_id,
        )

    def approve_action(
        self,
        action_id: str,
        reviewer: str = "operator",
        note: str = "",
    ) -> ExecutionResult:
        """Approve a pending action and record its simulated execution."""
        execution = self._get_pending_execution(action_id)
        now = utc_now()

        updated = execution.model_copy(
            update={
                "status": ActionStatus.APPROVED_AND_EXECUTED,
                "executed": True,
                "message": (
                    f"Action '{action_id}' approved by {reviewer} and executed: "
                    f"{execution.recommended_action}."
                ),
                "reviewed_by": reviewer,
                "review_note": note,
                "reviewed_at": now,
                "executed_at": now,
            }
        )
        self.db.update_execution(updated)
        self.db.save_audit_log(
            AuditLogEntry(
                event_type="action_approved",
                machine_id=updated.machine_id,
                action_id=updated.action_id,
                details={
                    "reviewer": reviewer,
                    "note": note,
                    "executed": True,
                    "status": updated.status.value,
                },
                timestamp=now,
            )
        )
        return updated

    def reject_action(
        self,
        action_id: str,
        reviewer: str = "operator",
        note: str = "",
    ) -> ExecutionResult:
        """Reject a pending action and record that it was not executed."""
        execution = self._get_pending_execution(action_id)
        now = utc_now()

        updated = execution.model_copy(
            update={
                "status": ActionStatus.REJECTED,
                "executed": False,
                "message": (
                    f"Action '{action_id}' rejected by {reviewer}. Action was NOT executed."
                ),
                "reviewed_by": reviewer,
                "review_note": note,
                "reviewed_at": now,
                "executed_at": None,
            }
        )
        self.db.update_execution(updated)
        self.db.save_audit_log(
            AuditLogEntry(
                event_type="action_rejected",
                machine_id=updated.machine_id,
                action_id=updated.action_id,
                details={
                    "reviewer": reviewer,
                    "note": note,
                    "executed": False,
                    "status": updated.status.value,
                },
                timestamp=now,
            )
        )
        return updated

    def _get_pending_execution(self, action_id: str) -> ExecutionResult:
        execution = self.db.get_execution_by_action_id(action_id)
        if execution is None:
            raise ActionNotFoundError(f"Action '{action_id}' was not found.")
        if execution.status != ActionStatus.PENDING_APPROVAL:
            raise InvalidActionStateError(
                f"Action '{action_id}' cannot be reviewed because its current status "
                f"is '{execution.status.value}'."
            )
        return execution
