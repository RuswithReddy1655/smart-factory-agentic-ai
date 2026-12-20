"""SQLite persistence layer for sensor readings, agent outputs, and execution history."""

from __future__ import annotations

import json
import re
import sqlite3
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Iterator

from backend.config import DEFAULT_DB_PATH
from backend.models import (
    ActionPriority,
    ActionStatus,
    AIInsight,
    AIInsightStatus,
    AnomalyReport,
    AuditLogEntry,
    Decision,
    DecisionType,
    ExecutionResult,
    RiskAssessment,
    RiskLevel,
    ScenarioType,
    SensorAnomaly,
    SensorReading,
    SeverityLevel,
    WorkflowApprovalStatus,
    WorkflowSyncStatus,
    utc_now,
)


def _redact_secrets(text: str | None) -> str | None:
    """Defense-in-depth redaction before persisting any AI text to SQLite."""
    if text is None:
        return None
    sanitized = re.sub(r"nvapi-[A-Za-z0-9_-]+", "[REDACTED_NVIDIA_KEY]", str(text))
    sanitized = re.sub(
        r"(Bearer\s+)[A-Za-z0-9._~+/=-]+",
        r"\1[REDACTED]",
        sanitized,
        flags=re.IGNORECASE,
    )
    return sanitized


def _dt_to_str(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


def _str_to_dt(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value is not None else None


class Database:
    """Thread-safe SQLite wrapper using parameterized queries."""

    def __init__(self, db_path: str | Path = DEFAULT_DB_PATH) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.initialize()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(str(self.db_path), timeout=15.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def initialize(self) -> None:
        """Create required database tables and indexes if they do not exist."""
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS sensor_readings (
                    reading_id TEXT PRIMARY KEY,
                    machine_id TEXT NOT NULL,
                    timestamp TEXT NOT NULL,
                    temperature REAL NOT NULL,
                    vibration REAL NOT NULL,
                    rpm REAL NOT NULL,
                    scenario TEXT
                );

                CREATE INDEX IF NOT EXISTS idx_sensor_readings_machine_time
                    ON sensor_readings (machine_id, timestamp DESC);

                CREATE TABLE IF NOT EXISTS anomaly_reports (
                    report_id TEXT PRIMARY KEY,
                    reading_id TEXT NOT NULL,
                    machine_id TEXT NOT NULL,
                    timestamp TEXT NOT NULL,
                    status TEXT NOT NULL,
                    has_anomaly INTEGER NOT NULL,
                    anomaly_count INTEGER NOT NULL,
                    anomalies_json TEXT NOT NULL,
                    summary TEXT NOT NULL,
                    FOREIGN KEY (reading_id) REFERENCES sensor_readings (reading_id)
                );

                CREATE TABLE IF NOT EXISTS risk_assessments (
                    assessment_id TEXT PRIMARY KEY,
                    reading_id TEXT NOT NULL,
                    report_id TEXT NOT NULL,
                    machine_id TEXT NOT NULL,
                    timestamp TEXT NOT NULL,
                    risk_score REAL NOT NULL,
                    risk_level TEXT NOT NULL,
                    score_breakdown_json TEXT NOT NULL,
                    estimated_failure_window TEXT NOT NULL,
                    recommendations_json TEXT NOT NULL,
                    summary TEXT NOT NULL,
                    FOREIGN KEY (reading_id) REFERENCES sensor_readings (reading_id),
                    FOREIGN KEY (report_id) REFERENCES anomaly_reports (report_id)
                );

                CREATE TABLE IF NOT EXISTS decisions (
                    action_id TEXT PRIMARY KEY,
                    reading_id TEXT NOT NULL,
                    report_id TEXT NOT NULL,
                    assessment_id TEXT NOT NULL,
                    machine_id TEXT NOT NULL,
                    timestamp TEXT NOT NULL,
                    decision_type TEXT NOT NULL,
                    recommended_action TEXT NOT NULL,
                    priority TEXT NOT NULL,
                    requires_approval INTEGER NOT NULL,
                    auto_executable INTEGER NOT NULL,
                    matched_rules_json TEXT NOT NULL,
                    parameters_json TEXT NOT NULL,
                    rationale TEXT NOT NULL,
                    FOREIGN KEY (reading_id) REFERENCES sensor_readings (reading_id),
                    FOREIGN KEY (report_id) REFERENCES anomaly_reports (report_id),
                    FOREIGN KEY (assessment_id) REFERENCES risk_assessments (assessment_id)
                );

                CREATE TABLE IF NOT EXISTS executions (
                    execution_id TEXT PRIMARY KEY,
                    action_id TEXT NOT NULL UNIQUE,
                    machine_id TEXT NOT NULL,
                    decision_type TEXT NOT NULL,
                    recommended_action TEXT NOT NULL,
                    priority TEXT NOT NULL,
                    requires_approval INTEGER NOT NULL,
                    status TEXT NOT NULL,
                    executed INTEGER NOT NULL,
                    message TEXT NOT NULL,
                    reviewed_by TEXT,
                    review_note TEXT,
                    created_at TEXT NOT NULL,
                    reviewed_at TEXT,
                    executed_at TEXT,
                    FOREIGN KEY (action_id) REFERENCES decisions (action_id)
                );

                CREATE TABLE IF NOT EXISTS audit_logs (
                    log_id TEXT PRIMARY KEY,
                    event_type TEXT NOT NULL,
                    machine_id TEXT NOT NULL,
                    action_id TEXT,
                    details_json TEXT NOT NULL,
                    timestamp TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS ai_insights (
                    insight_id TEXT PRIMARY KEY,
                    reading_id TEXT,
                    report_id TEXT,
                    assessment_id TEXT,
                    action_id TEXT,
                    machine_id TEXT NOT NULL,
                    source TEXT NOT NULL,
                    model TEXT,
                    status TEXT NOT NULL,
                    available INTEGER NOT NULL,
                    failure_explanation TEXT NOT NULL,
                    likely_causes_json TEXT NOT NULL,
                    preventive_recommendations_json TEXT NOT NULL,
                    confidence_note TEXT NOT NULL,
                    latency_ms REAL,
                    prompt_tokens INTEGER,
                    completion_tokens INTEGER,
                    total_tokens INTEGER,
                    error_message TEXT,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (reading_id) REFERENCES sensor_readings (reading_id),
                    FOREIGN KEY (report_id) REFERENCES anomaly_reports (report_id),
                    FOREIGN KEY (assessment_id) REFERENCES risk_assessments (assessment_id),
                    FOREIGN KEY (action_id) REFERENCES decisions (action_id)
                );

                CREATE INDEX IF NOT EXISTS idx_ai_insights_machine_id
                    ON ai_insights (machine_id);
                CREATE INDEX IF NOT EXISTS idx_ai_insights_reading_id
                    ON ai_insights (reading_id);
                CREATE INDEX IF NOT EXISTS idx_ai_insights_action_id
                    ON ai_insights (action_id);
                CREATE INDEX IF NOT EXISTS idx_ai_insights_created_at
                    ON ai_insights (created_at DESC);
                CREATE INDEX IF NOT EXISTS idx_ai_insights_status
                    ON ai_insights (status);
                CREATE UNIQUE INDEX IF NOT EXISTS idx_ai_insights_unique_action
                    ON ai_insights (action_id)
                    WHERE action_id IS NOT NULL;

                CREATE TABLE IF NOT EXISTS workflow_approvals (
                    action_id TEXT PRIMARY KEY,
                    trigger_id TEXT,
                    execution_id TEXT,
                    resume_url TEXT,
                    workflow_sync_status TEXT NOT NULL,
                    decision TEXT,
                    last_http_status INTEGER,
                    last_error TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    resumed_at TEXT,
                    FOREIGN KEY (action_id) REFERENCES decisions (action_id)
                );

                CREATE INDEX IF NOT EXISTS idx_workflow_approvals_trigger_id
                    ON workflow_approvals (trigger_id);
                CREATE INDEX IF NOT EXISTS idx_workflow_approvals_status
                    ON workflow_approvals (workflow_sync_status);
                """
            )

    def ping(self) -> bool:
        """Verify database connectivity."""
        with self._connect() as conn:
            row = conn.execute("SELECT 1 AS ok;").fetchone()
            return bool(row and row["ok"] == 1)

    # --- Sensor Readings ---

    def save_sensor_reading(self, reading: SensorReading) -> SensorReading:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO sensor_readings (
                    reading_id, machine_id, timestamp, temperature, vibration, rpm, scenario
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    reading.reading_id,
                    reading.machine_id,
                    _dt_to_str(reading.timestamp),
                    reading.temperature,
                    reading.vibration,
                    reading.rpm,
                    reading.scenario.value if reading.scenario else None,
                ),
            )
        return reading

    def get_sensor_reading(self, reading_id: str) -> SensorReading | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM sensor_readings WHERE reading_id = ?",
                (reading_id,),
            ).fetchone()
        return self._row_to_reading(row) if row else None

    def get_sensor_readings(
        self, machine_id: str | None = None, limit: int = 20
    ) -> list[SensorReading]:
        bounded_limit = max(1, min(limit, 500))
        with self._connect() as conn:
            if machine_id:
                rows = conn.execute(
                    """
                    SELECT * FROM sensor_readings
                    WHERE machine_id = ?
                    ORDER BY timestamp DESC, rowid DESC
                    LIMIT ?
                    """,
                    (machine_id, bounded_limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT * FROM sensor_readings
                    ORDER BY timestamp DESC, rowid DESC
                    LIMIT ?
                    """,
                    (bounded_limit,),
                ).fetchall()
        return [self._row_to_reading(row) for row in rows]

    @staticmethod
    def _row_to_reading(row: sqlite3.Row) -> SensorReading:
        scenario_raw = row["scenario"]
        return SensorReading(
            reading_id=row["reading_id"],
            machine_id=row["machine_id"],
            timestamp=_str_to_dt(row["timestamp"]),
            temperature=row["temperature"],
            vibration=row["vibration"],
            rpm=row["rpm"],
            scenario=ScenarioType(scenario_raw) if scenario_raw else None,
        )

    # --- Anomaly Reports ---

    def save_anomaly_report(self, report: AnomalyReport) -> AnomalyReport:
        anomalies_json = json.dumps([item.model_dump(mode="json") for item in report.anomalies])
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO anomaly_reports (
                    report_id, reading_id, machine_id, timestamp, status,
                    has_anomaly, anomaly_count, anomalies_json, summary
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    report.report_id,
                    report.reading_id,
                    report.machine_id,
                    _dt_to_str(report.timestamp),
                    report.status.value,
                    int(report.has_anomaly),
                    report.anomaly_count,
                    anomalies_json,
                    report.summary,
                ),
            )
        return report

    def get_anomaly_report(self, report_id: str) -> AnomalyReport | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM anomaly_reports WHERE report_id = ?",
                (report_id,),
            ).fetchone()
        if not row:
            return None
        anomalies = [SensorAnomaly(**item) for item in json.loads(row["anomalies_json"])]
        return AnomalyReport(
            report_id=row["report_id"],
            reading_id=row["reading_id"],
            machine_id=row["machine_id"],
            timestamp=_str_to_dt(row["timestamp"]),
            status=SeverityLevel(row["status"]),
            has_anomaly=bool(row["has_anomaly"]),
            anomaly_count=row["anomaly_count"],
            anomalies=anomalies,
            summary=row["summary"],
        )

    # --- Risk Assessments ---

    def save_risk_assessment(self, assessment: RiskAssessment) -> RiskAssessment:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO risk_assessments (
                    assessment_id, reading_id, report_id, machine_id, timestamp,
                    risk_score, risk_level, score_breakdown_json,
                    estimated_failure_window, recommendations_json, summary
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    assessment.assessment_id,
                    assessment.reading_id,
                    assessment.report_id,
                    assessment.machine_id,
                    _dt_to_str(assessment.timestamp),
                    assessment.risk_score,
                    assessment.risk_level.value,
                    json.dumps(assessment.score_breakdown),
                    assessment.estimated_failure_window,
                    json.dumps(assessment.recommendations),
                    assessment.summary,
                ),
            )
        return assessment

    def get_risk_assessment(self, assessment_id: str) -> RiskAssessment | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM risk_assessments WHERE assessment_id = ?",
                (assessment_id,),
            ).fetchone()
        if not row:
            return None
        return RiskAssessment(
            assessment_id=row["assessment_id"],
            reading_id=row["reading_id"],
            report_id=row["report_id"],
            machine_id=row["machine_id"],
            timestamp=_str_to_dt(row["timestamp"]),
            risk_score=row["risk_score"],
            risk_level=RiskLevel(row["risk_level"]),
            score_breakdown=json.loads(row["score_breakdown_json"]),
            estimated_failure_window=row["estimated_failure_window"],
            recommendations=json.loads(row["recommendations_json"]),
            summary=row["summary"],
        )

    # --- Decisions ---

    def save_decision(self, decision: Decision) -> Decision:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO decisions (
                    action_id, reading_id, report_id, assessment_id, machine_id,
                    timestamp, decision_type, recommended_action, priority,
                    requires_approval, auto_executable, matched_rules_json,
                    parameters_json, rationale
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    decision.action_id,
                    decision.reading_id,
                    decision.report_id,
                    decision.assessment_id,
                    decision.machine_id,
                    _dt_to_str(decision.timestamp),
                    decision.decision_type.value,
                    decision.recommended_action,
                    decision.priority.value,
                    int(decision.requires_approval),
                    int(decision.auto_executable),
                    json.dumps(decision.matched_rules),
                    json.dumps(decision.parameters),
                    decision.rationale,
                ),
            )
        return decision

    def get_decision(self, action_id: str) -> Decision | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM decisions WHERE action_id = ?",
                (action_id,),
            ).fetchone()
        if not row:
            return None
        return Decision(
            action_id=row["action_id"],
            reading_id=row["reading_id"],
            report_id=row["report_id"],
            assessment_id=row["assessment_id"],
            machine_id=row["machine_id"],
            timestamp=_str_to_dt(row["timestamp"]),
            decision_type=DecisionType(row["decision_type"]),
            recommended_action=row["recommended_action"],
            priority=ActionPriority(row["priority"]),
            requires_approval=bool(row["requires_approval"]),
            auto_executable=bool(row["auto_executable"]),
            matched_rules=json.loads(row["matched_rules_json"]),
            parameters=json.loads(row["parameters_json"]),
            rationale=row["rationale"],
        )

    # --- Executions ---

    def save_execution(self, execution: ExecutionResult) -> ExecutionResult:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO executions (
                    execution_id, action_id, machine_id, decision_type,
                    recommended_action, priority, requires_approval, status,
                    executed, message, reviewed_by, review_note,
                    created_at, reviewed_at, executed_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    execution.execution_id,
                    execution.action_id,
                    execution.machine_id,
                    execution.decision_type.value,
                    execution.recommended_action,
                    execution.priority.value,
                    int(execution.requires_approval),
                    execution.status.value,
                    int(execution.executed),
                    execution.message,
                    execution.reviewed_by,
                    execution.review_note,
                    _dt_to_str(execution.created_at),
                    _dt_to_str(execution.reviewed_at),
                    _dt_to_str(execution.executed_at),
                ),
            )
        return execution

    def update_execution(self, execution: ExecutionResult) -> ExecutionResult:
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE executions
                SET status = ?,
                    executed = ?,
                    message = ?,
                    reviewed_by = ?,
                    review_note = ?,
                    reviewed_at = ?,
                    executed_at = ?
                WHERE action_id = ?
                """,
                (
                    execution.status.value,
                    int(execution.executed),
                    execution.message,
                    execution.reviewed_by,
                    execution.review_note,
                    _dt_to_str(execution.reviewed_at),
                    _dt_to_str(execution.executed_at),
                    execution.action_id,
                ),
            )
        return execution

    def get_execution_by_action_id(self, action_id: str) -> ExecutionResult | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM executions WHERE action_id = ?",
                (action_id,),
            ).fetchone()
        return self._row_to_execution(row) if row else None

    def get_execution_history(self, limit: int = 50) -> list[ExecutionResult]:
        bounded_limit = max(1, min(limit, 500))
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM executions
                ORDER BY created_at DESC, rowid DESC
                LIMIT ?
                """,
                (bounded_limit,),
            ).fetchall()
        return [self._row_to_execution(row) for row in rows]

    @staticmethod
    def _row_to_execution(row: sqlite3.Row) -> ExecutionResult:
        return ExecutionResult(
            execution_id=row["execution_id"],
            action_id=row["action_id"],
            machine_id=row["machine_id"],
            decision_type=DecisionType(row["decision_type"]),
            recommended_action=row["recommended_action"],
            priority=ActionPriority(row["priority"]),
            requires_approval=bool(row["requires_approval"]),
            status=ActionStatus(row["status"]),
            executed=bool(row["executed"]),
            message=row["message"],
            reviewed_by=row["reviewed_by"],
            review_note=row["review_note"],
            created_at=_str_to_dt(row["created_at"]),
            reviewed_at=_str_to_dt(row["reviewed_at"]),
            executed_at=_str_to_dt(row["executed_at"]),
        )

    # --- Audit Logs ---

    def save_audit_log(self, entry: AuditLogEntry) -> AuditLogEntry:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO audit_logs (
                    log_id, event_type, machine_id, action_id, details_json, timestamp
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    entry.log_id,
                    entry.event_type,
                    entry.machine_id,
                    entry.action_id,
                    json.dumps(entry.details),
                    _dt_to_str(entry.timestamp),
                ),
            )
        return entry

    def get_audit_logs(self, action_id: str | None = None, limit: int = 100) -> list[AuditLogEntry]:
        bounded_limit = max(1, min(limit, 500))
        with self._connect() as conn:
            if action_id:
                rows = conn.execute(
                    """
                    SELECT * FROM audit_logs
                    WHERE action_id = ?
                    ORDER BY timestamp ASC, rowid ASC
                    LIMIT ?
                    """,
                    (action_id, bounded_limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT * FROM audit_logs
                    ORDER BY timestamp DESC, rowid DESC
                    LIMIT ?
                    """,
                    (bounded_limit,),
                ).fetchall()
        return [
            AuditLogEntry(
                log_id=row["log_id"],
                event_type=row["event_type"],
                machine_id=row["machine_id"],
                action_id=row["action_id"],
                details=json.loads(row["details_json"]),
                timestamp=_str_to_dt(row["timestamp"]),
            )
            for row in rows
        ]

    # --- AI Insights (Additive Level 2B Table) ---

    def save_ai_insight(self, insight: AIInsight) -> AIInsight:
        """Persist an advisory AIInsight transactionally without duplicating requests.

        If an insight with the same insight_id or non-null action_id already exists,
        returns the existing persisted row unchanged.
        """
        machine_id = insight.machine_id or "UNKNOWN"
        token_usage = insight.token_usage or {}
        prompt_tokens = token_usage.get("prompt_tokens")
        completion_tokens = token_usage.get("completion_tokens")
        total_tokens = token_usage.get("total_tokens")

        safe_explanation = _redact_secrets(insight.failure_explanation) or ""
        safe_confidence = _redact_secrets(insight.confidence_note) or ""
        safe_error = _redact_secrets(insight.error_summary)
        safe_causes = [_redact_secrets(str(c)) or "" for c in insight.likely_causes]
        safe_recs = [_redact_secrets(str(r)) or "" for r in insight.preventive_recommendations]

        with self._connect() as conn:
            cursor = conn.execute(
                """
                INSERT OR IGNORE INTO ai_insights (
                    insight_id, reading_id, report_id, assessment_id, action_id,
                    machine_id, source, model, status, available,
                    failure_explanation, likely_causes_json,
                    preventive_recommendations_json, confidence_note,
                    latency_ms, prompt_tokens, completion_tokens, total_tokens,
                    error_message, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    insight.insight_id,
                    insight.reading_id,
                    insight.report_id,
                    insight.assessment_id,
                    insight.action_id,
                    machine_id,
                    insight.source,
                    insight.model,
                    insight.status.value,
                    int(insight.available),
                    safe_explanation,
                    json.dumps(safe_causes),
                    json.dumps(safe_recs),
                    safe_confidence,
                    insight.latency_ms,
                    prompt_tokens,
                    completion_tokens,
                    total_tokens,
                    safe_error,
                    _dt_to_str(insight.timestamp),
                ),
            )
            if cursor.rowcount == 0:
                existing_row = conn.execute(
                    "SELECT * FROM ai_insights WHERE insight_id = ?",
                    (insight.insight_id,),
                ).fetchone()
                if existing_row is None and insight.action_id is not None:
                    existing_row = conn.execute(
                        "SELECT * FROM ai_insights WHERE action_id = ?",
                        (insight.action_id,),
                    ).fetchone()
                if existing_row is not None:
                    return self._row_to_ai_insight(existing_row)
        return insight.model_copy(
            update={
                "machine_id": machine_id,
                "failure_explanation": safe_explanation,
                "likely_causes": safe_causes,
                "preventive_recommendations": safe_recs,
                "confidence_note": safe_confidence,
                "error_summary": safe_error,
            }
        )

    def get_ai_insight(self, insight_id: str) -> AIInsight | None:
        """Fetch a single historical AI insight by its insight_id."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM ai_insights WHERE insight_id = ?",
                (insight_id,),
            ).fetchone()
        return self._row_to_ai_insight(row) if row else None

    def get_ai_insights(
        self,
        *,
        machine_id: str | None = None,
        status: str | None = None,
        reading_id: str | None = None,
        action_id: str | None = None,
        limit: int = 50,
    ) -> list[AIInsight]:
        """Retrieve historical AI insights with optional parameterized filters."""
        bounded_limit = max(1, min(limit, 500))
        clauses: list[str] = []
        params: list[object] = []

        if machine_id:
            clauses.append("machine_id = ?")
            params.append(machine_id)
        if status:
            clauses.append("status = ?")
            params.append(status)
        if reading_id:
            clauses.append("reading_id = ?")
            params.append(reading_id)
        if action_id:
            clauses.append("action_id = ?")
            params.append(action_id)

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        query = (
            f"SELECT * FROM ai_insights {where_sql} "
            "ORDER BY created_at DESC, rowid DESC LIMIT ?"
        )
        params.append(bounded_limit)

        with self._connect() as conn:
            rows = conn.execute(query, tuple(params)).fetchall()
        return [self._row_to_ai_insight(row) for row in rows]

    @staticmethod
    def _row_to_ai_insight(row: sqlite3.Row) -> AIInsight:
        token_usage: dict[str, int] | None = None
        if (
            row["prompt_tokens"] is not None
            or row["completion_tokens"] is not None
            or row["total_tokens"] is not None
        ):
            token_usage = {
                "prompt_tokens": int(row["prompt_tokens"] or 0),
                "completion_tokens": int(row["completion_tokens"] or 0),
                "total_tokens": int(row["total_tokens"] or 0),
            }
        return AIInsight(
            insight_id=row["insight_id"],
            reading_id=row["reading_id"],
            report_id=row["report_id"],
            assessment_id=row["assessment_id"],
            action_id=row["action_id"],
            machine_id=row["machine_id"],
            source=row["source"],
            model=row["model"],
            status=AIInsightStatus(row["status"]),
            available=bool(row["available"]),
            failure_explanation=row["failure_explanation"] or "",
            likely_causes=json.loads(row["likely_causes_json"] or "[]"),
            preventive_recommendations=json.loads(
                row["preventive_recommendations_json"] or "[]"
            ),
            confidence_note=row["confidence_note"] or "",
            latency_ms=row["latency_ms"],
            token_usage=token_usage,
            error_summary=row["error_message"],
            timestamp=_str_to_dt(row["created_at"]),
        )

    # --- Workflow Approval Sync (Additive table; resume_url kept strictly server-side) ---

    def upsert_workflow_approval(
        self,
        *,
        action_id: str,
        workflow_sync_status: WorkflowSyncStatus,
        trigger_id: str | None = None,
        execution_id: str | None = None,
        resume_url: str | None = None,
        decision: str | None = None,
        last_http_status: int | None = None,
        last_error: str | None = None,
        resumed_at: datetime | None = None,
    ) -> WorkflowApprovalStatus:
        """Create or update server-side correlation between an action_id and an n8n Wait node."""
        now = utc_now()
        now_str = _dt_to_str(now)
        safe_err = _redact_secrets(last_error)

        with self._connect() as conn:
            existing = conn.execute(
                "SELECT * FROM workflow_approvals WHERE action_id = ?",
                (action_id,),
            ).fetchone()
            if existing is None:
                conn.execute(
                    """
                    INSERT INTO workflow_approvals (
                        action_id, trigger_id, execution_id, resume_url,
                        workflow_sync_status, decision, last_http_status, last_error,
                        created_at, updated_at, resumed_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        action_id,
                        trigger_id,
                        execution_id,
                        resume_url,
                        workflow_sync_status.value,
                        decision,
                        last_http_status,
                        safe_err,
                        now_str,
                        now_str,
                        _dt_to_str(resumed_at),
                    ),
                )
            else:
                conn.execute(
                    """
                    UPDATE workflow_approvals
                    SET trigger_id = COALESCE(?, trigger_id),
                        execution_id = COALESCE(?, execution_id),
                        resume_url = COALESCE(?, resume_url),
                        workflow_sync_status = ?,
                        decision = COALESCE(?, decision),
                        last_http_status = ?,
                        last_error = ?,
                        updated_at = ?,
                        resumed_at = COALESCE(?, resumed_at)
                    WHERE action_id = ?
                    """,
                    (
                        trigger_id,
                        execution_id,
                        resume_url,
                        workflow_sync_status.value,
                        decision,
                        last_http_status,
                        safe_err,
                        now_str,
                        _dt_to_str(resumed_at),
                        action_id,
                    ),
                )
            row = conn.execute(
                "SELECT * FROM workflow_approvals WHERE action_id = ?",
                (action_id,),
            ).fetchone()
        return self._row_to_workflow_approval_public(row)

    def get_workflow_approval_internal(
        self, action_id: str
    ) -> tuple[WorkflowApprovalStatus, str | None] | None:
        """Internal server-only lookup returning both public status and secret resume_url."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM workflow_approvals WHERE action_id = ?",
                (action_id,),
            ).fetchone()
        if row is None:
            return None
        return self._row_to_workflow_approval_public(row), row["resume_url"]

    def get_workflow_approval_status(self, action_id: str) -> WorkflowApprovalStatus | None:
        """Public secret-free status lookup (never selects resume_url)."""
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT action_id, trigger_id, execution_id,
                       CASE WHEN resume_url IS NOT NULL AND resume_url != '' THEN 1 ELSE 0 END AS has_cb,
                       workflow_sync_status, decision, last_http_status, last_error,
                       created_at, updated_at, resumed_at
                FROM workflow_approvals
                WHERE action_id = ?
                """,
                (action_id,),
            ).fetchone()
        if row is None:
            return None
        return self._projection_to_workflow_approval(row)

    def list_workflow_approval_statuses(
        self, *, limit: int = 50
    ) -> list[WorkflowApprovalStatus]:
        """List secret-free approval sync records newest first (never selects resume_url)."""
        bounded = max(1, min(limit, 500))
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT action_id, trigger_id, execution_id,
                       CASE WHEN resume_url IS NOT NULL AND resume_url != '' THEN 1 ELSE 0 END AS has_cb,
                       workflow_sync_status, decision, last_http_status, last_error,
                       created_at, updated_at, resumed_at
                FROM workflow_approvals
                ORDER BY updated_at DESC, rowid DESC
                LIMIT ?
                """,
                (bounded,),
            ).fetchall()
        return [self._projection_to_workflow_approval(row) for row in rows]

    @staticmethod
    def _row_to_workflow_approval_public(row: sqlite3.Row) -> WorkflowApprovalStatus:
        has_cb = bool(row["resume_url"])
        return WorkflowApprovalStatus(
            action_id=row["action_id"],
            trigger_id=row["trigger_id"],
            execution_id=row["execution_id"],
            has_resume_callback=has_cb,
            workflow_sync_status=WorkflowSyncStatus(row["workflow_sync_status"]),
            decision=row["decision"],
            last_http_status=row["last_http_status"],
            last_error=row["last_error"],
            created_at=_str_to_dt(row["created_at"]),
            updated_at=_str_to_dt(row["updated_at"]),
            resumed_at=_str_to_dt(row["resumed_at"]),
        )

    @staticmethod
    def _projection_to_workflow_approval(row: sqlite3.Row) -> WorkflowApprovalStatus:
        return WorkflowApprovalStatus(
            action_id=row["action_id"],
            trigger_id=row["trigger_id"],
            execution_id=row["execution_id"],
            has_resume_callback=bool(row["has_cb"]),
            workflow_sync_status=WorkflowSyncStatus(row["workflow_sync_status"]),
            decision=row["decision"],
            last_http_status=row["last_http_status"],
            last_error=row["last_error"],
            created_at=_str_to_dt(row["created_at"]),
            updated_at=_str_to_dt(row["updated_at"]),
            resumed_at=_str_to_dt(row["resumed_at"]),
        )
