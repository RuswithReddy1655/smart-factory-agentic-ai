"""Decision Agent: evaluates factory business rules and determines approval needs."""

from __future__ import annotations

from backend.models import (
    ActionPriority,
    AnomalyReport,
    Decision,
    DecisionType,
    RiskAssessment,
    RiskLevel,
    SeverityLevel,
)


class DecisionAgent:
    """Applies transparent factory business rules to produce corrective decisions."""

    def decide(
        self,
        anomaly_report: AnomalyReport,
        risk_assessment: RiskAssessment,
    ) -> Decision:
        """Evaluate rules against anomaly and risk outputs to recommend an action."""
        matched_rules: list[str] = []
        critical_metrics: list[str] = []
        warning_metrics: list[str] = []

        for anomaly in anomaly_report.anomalies:
            if anomaly.severity == SeverityLevel.CRITICAL:
                critical_metrics.append(anomaly.metric)
                matched_rules.append(f"RULE_CRITICAL_{anomaly.metric.upper()}")
            elif anomaly.severity == SeverityLevel.WARNING:
                warning_metrics.append(anomaly.metric)
                matched_rules.append(f"RULE_WARNING_{anomaly.metric.upper()}")

        if risk_assessment.risk_level == RiskLevel.CRITICAL:
            matched_rules.append("RULE_CRITICAL_RISK_SCORE")
        elif risk_assessment.risk_level == RiskLevel.HIGH:
            matched_rules.append("RULE_HIGH_RISK_SCORE")
        elif risk_assessment.risk_level == RiskLevel.MEDIUM:
            matched_rules.append("RULE_MEDIUM_RISK_SCORE")

        # Critical rules ALWAYS require human approval and are never auto-executed.
        if critical_metrics or risk_assessment.risk_level == RiskLevel.CRITICAL:
            reasons = []
            if critical_metrics:
                reasons.append(f"critical sensor breach ({', '.join(critical_metrics)})")
            if risk_assessment.risk_level == RiskLevel.CRITICAL:
                reasons.append(f"critical failure risk score ({risk_assessment.risk_score}/100)")
            rationale = (
                f"Triggered emergency shutdown policy due to {' and '.join(reasons)}. "
                "Human operator approval is mandatory before halting production equipment."
            )
            return Decision(
                reading_id=anomaly_report.reading_id,
                report_id=anomaly_report.report_id,
                assessment_id=risk_assessment.assessment_id,
                machine_id=anomaly_report.machine_id,
                timestamp=anomaly_report.timestamp,
                decision_type=DecisionType.EMERGENCY_SHUTDOWN,
                recommended_action=(
                    f"Emergency shutdown of {anomaly_report.machine_id} and dispatch maintenance team"
                ),
                priority=ActionPriority.CRITICAL,
                requires_approval=True,
                auto_executable=False,
                matched_rules=matched_rules,
                parameters={
                    "target_rpm": 0,
                    "notify_supervisor": True,
                    "create_work_order": True,
                    "critical_metrics": critical_metrics,
                },
                rationale=rationale,
            )

        # High risk without critical sensor threshold breach: throttle & inspect automatically.
        if risk_assessment.risk_level == RiskLevel.HIGH or len(warning_metrics) >= 2:
            matched_rules.append("RULE_MULTI_WARNING_THROTTLE")
            return Decision(
                reading_id=anomaly_report.reading_id,
                report_id=anomaly_report.report_id,
                assessment_id=risk_assessment.assessment_id,
                machine_id=anomaly_report.machine_id,
                timestamp=anomaly_report.timestamp,
                decision_type=DecisionType.THROTTLE_AND_INSPECT,
                recommended_action=(
                    f"Reduce {anomaly_report.machine_id} load by 15%, increase cooling, "
                    "and schedule urgent inspection"
                ),
                priority=ActionPriority.HIGH,
                requires_approval=False,
                auto_executable=True,
                matched_rules=matched_rules,
                parameters={
                    "load_reduction_percent": 15,
                    "cooling_boost": True,
                    "warning_metrics": warning_metrics,
                },
                rationale=(
                    f"Elevated risk ({risk_assessment.risk_score}/100) with warning metrics "
                    f"({', '.join(warning_metrics) or 'none'}). Safe protective throttling applied."
                ),
            )

        # Single warning or medium risk: schedule preventive maintenance.
        if warning_metrics or risk_assessment.risk_level == RiskLevel.MEDIUM:
            return Decision(
                reading_id=anomaly_report.reading_id,
                report_id=anomaly_report.report_id,
                assessment_id=risk_assessment.assessment_id,
                machine_id=anomaly_report.machine_id,
                timestamp=anomaly_report.timestamp,
                decision_type=DecisionType.SCHEDULE_MAINTENANCE,
                recommended_action=(
                    f"Schedule preventive maintenance for {anomaly_report.machine_id}"
                ),
                priority=ActionPriority.MEDIUM,
                requires_approval=False,
                auto_executable=True,
                matched_rules=matched_rules,
                parameters={
                    "maintenance_window_hours": 48,
                    "warning_metrics": warning_metrics,
                },
                rationale=(
                    f"Warning anomaly detected ({', '.join(warning_metrics) or 'moderate risk'}). "
                    "Logged preventive maintenance ticket without halting production."
                ),
            )

        # Normal operation.
        matched_rules.append("RULE_NORMAL_OPERATION")
        return Decision(
            reading_id=anomaly_report.reading_id,
            report_id=anomaly_report.report_id,
            assessment_id=risk_assessment.assessment_id,
            machine_id=anomaly_report.machine_id,
            timestamp=anomaly_report.timestamp,
            decision_type=DecisionType.CONTINUE_MONITORING,
            recommended_action=f"Continue standard monitoring for {anomaly_report.machine_id}",
            priority=ActionPriority.LOW,
            requires_approval=False,
            auto_executable=True,
            matched_rules=matched_rules,
            parameters={"polling_interval_seconds": 60},
            rationale=(
                f"All telemetry metrics are within normal operating limits "
                f"(risk score: {risk_assessment.risk_score}/100)."
            ),
        )
