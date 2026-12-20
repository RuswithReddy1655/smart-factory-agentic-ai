"""Read-only SQLite data access layer for the Streamlit dashboard.

All write operations MUST go through the FastAPI backend so approval rules,
audit logs, and schema integrity remain strictly enforced in one place.
"""

from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pandas as pd

from backend.config import DEFAULT_DB_PATH
from frontend.utils.formatting import safe_json_loads

EXPECTED_TABLES = (
    "sensor_readings",
    "anomaly_reports",
    "risk_assessments",
    "decisions",
    "executions",
    "audit_logs",
    "ai_insights",
    "workflow_approvals",
)

# Machine IDs matching scenario keywords or placeholder strings are rejected
# as invalid telemetry sources (e.g. accidental API test payload {"machine_id": "critical"}).
RESERVED_INVALID_MACHINE_IDS = frozenset(
    {
        "normal",
        "warning",
        "critical",
        "test",
        "unknown",
        "none",
        "null",
        "n/a",
        "na",
        "string",
        "scenario",
    }
)
_MACHINE_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{1,63}$")


def is_valid_machine_id(machine_id: Any) -> bool:
    """Return True if machine_id is a valid factory asset identifier."""
    if not isinstance(machine_id, str):
        return False
    cleaned = machine_id.strip()
    if not cleaned:
        return False
    if cleaned.lower() in RESERVED_INVALID_MACHINE_IDS:
        return False
    return bool(_MACHINE_ID_PATTERN.match(cleaned))


def filter_pending_executions(executions_df: pd.DataFrame) -> pd.DataFrame:
    """Canonical filter for actions genuinely awaiting human approval.

    Excludes approved, rejected, and already-executed actions.
    """
    if executions_df.empty:
        return executions_df.copy()

    mask = executions_df["status"] == "pending_approval"
    if "executed" in executions_df.columns:
        mask = mask & (~executions_df["executed"].astype(bool))
    if "requires_approval" in executions_df.columns:
        mask = mask & (executions_df["requires_approval"].astype(bool))
    return executions_df[mask].copy()


@dataclass
class DatabaseSnapshot:
    """Complete read-only snapshot of the factory SQLite tables."""

    connected: bool
    db_path: str
    error: str | None = None
    tables_found: list[str] = field(default_factory=list)
    sensor_readings: pd.DataFrame = field(default_factory=pd.DataFrame)
    anomaly_reports: pd.DataFrame = field(default_factory=pd.DataFrame)
    risk_assessments: pd.DataFrame = field(default_factory=pd.DataFrame)
    decisions: pd.DataFrame = field(default_factory=pd.DataFrame)
    executions: pd.DataFrame = field(default_factory=pd.DataFrame)
    audit_logs: pd.DataFrame = field(default_factory=pd.DataFrame)
    ai_insights: pd.DataFrame = field(default_factory=pd.DataFrame)
    workflow_approvals: pd.DataFrame = field(default_factory=pd.DataFrame)
    excluded_machine_ids: list[str] = field(default_factory=list)
    excluded_record_counts: dict[str, int] = field(default_factory=dict)

    @property
    def table_counts(self) -> dict[str, int]:
        return {
            "sensor_readings": len(self.sensor_readings),
            "anomaly_reports": len(self.anomaly_reports),
            "risk_assessments": len(self.risk_assessments),
            "decisions": len(self.decisions),
            "executions": len(self.executions),
            "audit_logs": len(self.audit_logs),
            "ai_insights": len(self.ai_insights),
            "workflow_approvals": len(self.workflow_approvals),
        }

    @property
    def total_excluded_records(self) -> int:
        return sum(self.excluded_record_counts.values())

    @property
    def is_empty(self) -> bool:
        return sum(self.table_counts.values()) == 0


def filter_valid_snapshot(snapshot: DatabaseSnapshot) -> DatabaseSnapshot:
    """Return a validated copy of snapshot excluding invalid machine IDs across all tables.

    Original database records are never modified or deleted.
    """
    if not snapshot.connected:
        return snapshot

    invalid_ids: set[str] = set()
    excluded_counts: dict[str, int] = {}

    def _filter_df(table_name: str, df: pd.DataFrame) -> pd.DataFrame:
        if df.empty or "machine_id" not in df.columns:
            excluded_counts[table_name] = 0
            return df.copy()
        valid_mask = df["machine_id"].apply(is_valid_machine_id)
        for bad_id in df.loc[~valid_mask, "machine_id"].dropna().unique().tolist():
            invalid_ids.add(str(bad_id))
        excluded_counts[table_name] = int((~valid_mask).sum())
        return df.loc[valid_mask].reset_index(drop=True)

    return DatabaseSnapshot(
        connected=snapshot.connected,
        db_path=snapshot.db_path,
        error=snapshot.error,
        tables_found=list(snapshot.tables_found),
        sensor_readings=_filter_df("sensor_readings", snapshot.sensor_readings),
        anomaly_reports=_filter_df("anomaly_reports", snapshot.anomaly_reports),
        risk_assessments=_filter_df("risk_assessments", snapshot.risk_assessments),
        decisions=_filter_df("decisions", snapshot.decisions),
        executions=_filter_df("executions", snapshot.executions),
        audit_logs=_filter_df("audit_logs", snapshot.audit_logs),
        ai_insights=_filter_df("ai_insights", snapshot.ai_insights),
        workflow_approvals=snapshot.workflow_approvals.copy(),
        excluded_machine_ids=sorted(invalid_ids),
        excluded_record_counts=excluded_counts,
    )


class FactoryDataLoader:
    """Reads existing Smart Factory SQLite tables without altering data or schema."""

    def __init__(self, db_path: str | Path = DEFAULT_DB_PATH) -> None:
        self.db_path = Path(db_path)

    def _open_readonly(self) -> sqlite3.Connection:
        if not self.db_path.exists():
            raise FileNotFoundError(f"Database file not found: {self.db_path}")
        resolved = self.db_path.resolve()
        conn = sqlite3.connect(f"file:{resolved}?mode=ro", uri=True, timeout=5.0)
        conn.row_factory = sqlite3.Row
        return conn

    def load_snapshot(self) -> DatabaseSnapshot:
        """Load all existing factory tables into Pandas DataFrames (read-only)."""
        try:
            conn = self._open_readonly()
        except FileNotFoundError as exc:
            return DatabaseSnapshot(
                connected=False,
                db_path=str(self.db_path),
                error=str(exc),
            )
        except sqlite3.Error as exc:
            return DatabaseSnapshot(
                connected=False,
                db_path=str(self.db_path),
                error=f"SQLite connection failed: {exc}",
            )

        try:
            tables_found = [
                row[0]
                for row in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name;"
                ).fetchall()
            ]
            data: dict[str, pd.DataFrame] = {}
            for table in EXPECTED_TABLES:
                if table in tables_found:
                    if table == "workflow_approvals":
                        # Defense in depth: never select resume_url into Streamlit memory.
                        df = pd.read_sql_query(
                            """
                            SELECT action_id, trigger_id, execution_id,
                                   CASE WHEN resume_url IS NOT NULL AND resume_url != '' THEN 1 ELSE 0 END AS has_resume_callback,
                                   workflow_sync_status, decision, last_http_status, last_error,
                                   created_at, updated_at, resumed_at
                            FROM workflow_approvals
                            """,
                            conn,
                        )
                    else:
                        df = pd.read_sql_query(f"SELECT * FROM {table}", conn)
                    data[table] = self._normalize_table(table, df)
                else:
                    data[table] = pd.DataFrame()

            return DatabaseSnapshot(
                connected=True,
                db_path=str(self.db_path),
                tables_found=tables_found,
                sensor_readings=data["sensor_readings"],
                anomaly_reports=data["anomaly_reports"],
                risk_assessments=data["risk_assessments"],
                decisions=data["decisions"],
                executions=data["executions"],
                audit_logs=data["audit_logs"],
                ai_insights=data["ai_insights"],
                workflow_approvals=data["workflow_approvals"],
            )
        except Exception as exc:
            return DatabaseSnapshot(
                connected=False,
                db_path=str(self.db_path),
                error=f"Failed to read database tables: {exc}",
            )
        finally:
            conn.close()

    @staticmethod
    def _normalize_table(table: str, df: pd.DataFrame) -> pd.DataFrame:
        if df.empty:
            return df

        result = df.copy()
        for col in ("timestamp", "created_at", "reviewed_at", "executed_at"):
            if col in result.columns:
                result[f"{col}_dt"] = pd.to_datetime(result[col], errors="coerce", utc=True)

        if table == "anomaly_reports":
            result["has_anomaly"] = result["has_anomaly"].astype(bool)
            result["anomalies_parsed"] = result["anomalies_json"].apply(
                lambda x: safe_json_loads(x, [])
            )
        elif table == "risk_assessments":
            result["score_breakdown_parsed"] = result["score_breakdown_json"].apply(
                lambda x: safe_json_loads(x, {})
            )
            result["recommendations_parsed"] = result["recommendations_json"].apply(
                lambda x: safe_json_loads(x, [])
            )
        elif table == "decisions":
            result["requires_approval"] = result["requires_approval"].astype(bool)
            result["auto_executable"] = result["auto_executable"].astype(bool)
            result["matched_rules_parsed"] = result["matched_rules_json"].apply(
                lambda x: safe_json_loads(x, [])
            )
            result["parameters_parsed"] = result["parameters_json"].apply(
                lambda x: safe_json_loads(x, {})
            )
        elif table == "executions":
            result["requires_approval"] = result["requires_approval"].astype(bool)
            result["executed"] = result["executed"].astype(bool)
        elif table == "audit_logs":
            result["details_parsed"] = result["details_json"].apply(
                lambda x: safe_json_loads(x, {})
            )
        elif table == "ai_insights":
            result["available"] = result["available"].astype(bool)
            result["likely_causes_parsed"] = result["likely_causes_json"].apply(
                lambda x: safe_json_loads(x, [])
            )
            result["preventive_recommendations_parsed"] = result[
                "preventive_recommendations_json"
            ].apply(lambda x: safe_json_loads(x, []))

        sort_col = "timestamp_dt" if "timestamp_dt" in result.columns else "created_at_dt"
        if sort_col in result.columns:
            result = result.sort_values(by=sort_col, ascending=False, na_position="last")
        return result.reset_index(drop=True)


def compute_machine_latest_status(snapshot: DatabaseSnapshot) -> pd.DataFrame:
    """Build per-machine latest telemetry, anomaly status, and risk summary.

    Filters out invalid machine IDs and guarantees exactly one row per valid machine
    based on its latest sensor reading timestamp.
    """
    readings = snapshot.sensor_readings
    if readings.empty:
        return pd.DataFrame()

    valid_readings = readings[readings["machine_id"].apply(is_valid_machine_id)].copy()
    if valid_readings.empty:
        return pd.DataFrame()

    # Keep strictly the single latest reading per machine_id.
    latest_readings = (
        valid_readings.sort_values(
            by=["timestamp_dt", "reading_id"],
            ascending=[False, False],
            na_position="last",
            kind="mergesort",
        )
        .drop_duplicates(subset=["machine_id"], keep="first")
        .reset_index(drop=True)
    )

    rows: list[dict[str, Any]] = []
    anomalies = snapshot.anomaly_reports
    risks = snapshot.risk_assessments

    for _, rec in latest_readings.iterrows():
        machine_id = rec["machine_id"]
        reading_id = rec["reading_id"]

        status = "unknown"
        anomaly_count = 0
        anomaly_summary = "No anomaly report recorded for latest reading."
        if not anomalies.empty:
            match = anomalies[anomalies["reading_id"] == reading_id]
            if match.empty:
                match = anomalies[anomalies["machine_id"] == machine_id].sort_values(
                    "timestamp_dt", ascending=False, na_position="last"
                )
            if not match.empty:
                latest_anm = match.iloc[0]
                status = str(latest_anm["status"])
                anomaly_count = int(latest_anm["anomaly_count"])
                anomaly_summary = str(latest_anm["summary"])

        risk_score: float | None = None
        risk_level: str | None = None
        failure_window = "—"
        if not risks.empty:
            rmatch = risks[risks["reading_id"] == reading_id]
            if rmatch.empty:
                rmatch = risks[risks["machine_id"] == machine_id].sort_values(
                    "timestamp_dt", ascending=False, na_position="last"
                )
            if not rmatch.empty:
                latest_risk = rmatch.iloc[0]
                risk_score = float(latest_risk["risk_score"])
                risk_level = str(latest_risk["risk_level"])
                failure_window = str(latest_risk["estimated_failure_window"])

        rows.append(
            {
                "machine_id": machine_id,
                "reading_id": reading_id,
                "status": status,
                "temperature": float(rec["temperature"]),
                "vibration": float(rec["vibration"]),
                "rpm": float(rec["rpm"]),
                "scenario": rec["scenario"] if pd.notna(rec["scenario"]) else None,
                "timestamp": rec["timestamp"],
                "timestamp_dt": rec["timestamp_dt"],
                "anomaly_count": anomaly_count,
                "anomaly_summary": anomaly_summary,
                "risk_score": risk_score,
                "risk_level": risk_level,
                "estimated_failure_window": failure_window,
            }
        )

    return pd.DataFrame(rows).sort_values("machine_id").reset_index(drop=True)


def compute_health_score(machine_df: pd.DataFrame) -> tuple[float | None, str]:
    """Compute a transparent factory health score (0-100) from latest per-machine state.

    Per-machine health:
    - If a PredictiveAgent risk score exists: `machine_health = max(0.0, 100.0 - risk_score)`
    - Otherwise fallback by latest anomaly status: normal=100, warning=60, critical=15, unknown=50

    Overall factory health = mean(machine_health) across all valid machines, rounded to 1 decimal.
    """
    if machine_df.empty:
        return None, "No valid machines"

    fallback_by_status = {
        "normal": 100.0,
        "warning": 60.0,
        "critical": 15.0,
        "unknown": 50.0,
    }
    per_machine_scores: list[float] = []
    risk_scores_used: list[float] = []

    for _, row in machine_df.iterrows():
        risk = row.get("risk_score")
        if risk is not None and pd.notna(risk):
            risk_val = float(risk)
            risk_scores_used.append(risk_val)
            per_machine_scores.append(max(0.0, min(100.0, 100.0 - risk_val)))
        else:
            st = str(row.get("status") or "unknown").lower()
            per_machine_scores.append(fallback_by_status.get(st, 50.0))

    avg_health = round(sum(per_machine_scores) / len(per_machine_scores), 1)
    used_risk_count = len(risk_scores_used)
    if used_risk_count == len(per_machine_scores):
        avg_risk = round(sum(risk_scores_used) / used_risk_count, 2)
        explanation = f"100 − avg latest risk ({avg_risk:.2f}) = {avg_health:.1f}%"
    else:
        explanation = (
            f"Mean per-machine health ({used_risk_count}/{len(per_machine_scores)} risk-scored)"
        )
    return avg_health, explanation


def compute_overview_kpis(snapshot: DatabaseSnapshot) -> dict[str, Any]:
    """Calculate validated KPI metrics strictly from stored SQLite records."""
    validated = (
        snapshot
        if snapshot.excluded_record_counts
        else filter_valid_snapshot(snapshot)
    )
    machine_df = compute_machine_latest_status(validated)
    total_machines = len(machine_df)
    operational = int((machine_df["status"] == "normal").sum()) if total_machines else 0
    warning = int((machine_df["status"] == "warning").sum()) if total_machines else 0
    critical = int((machine_df["status"] == "critical").sum()) if total_machines else 0

    total_readings = len(validated.sensor_readings)
    detected_anomalies = (
        int(validated.anomaly_reports["anomaly_count"].sum())
        if not validated.anomaly_reports.empty
        else 0
    )
    anomaly_report_count = (
        int(validated.anomaly_reports["has_anomaly"].sum())
        if not validated.anomaly_reports.empty
        else 0
    )
    avg_risk = (
        round(float(validated.risk_assessments["risk_score"].mean()), 2)
        if not validated.risk_assessments.empty
        else None
    )
    latest_avg_risk = (
        round(float(machine_df["risk_score"].dropna().mean()), 2)
        if total_machines and not machine_df["risk_score"].dropna().empty
        else None
    )
    pending_df = filter_pending_executions(validated.executions)
    pending_approvals = len(pending_df)

    factory_health_score, health_formula = compute_health_score(machine_df)

    return {
        "total_machines": total_machines,
        "operational_machines": operational,
        "warning_machines": warning,
        "critical_machines": critical,
        "total_readings": total_readings,
        "detected_anomalies": detected_anomalies,
        "anomaly_report_count": anomaly_report_count,
        "average_risk_score": avg_risk,
        "latest_average_risk_score": latest_avg_risk,
        "pending_approvals": pending_approvals,
        "factory_health_score": factory_health_score,
        "health_formula": health_formula,
        "machine_status_df": machine_df,
        "excluded_machine_ids": validated.excluded_machine_ids,
        "excluded_record_counts": validated.excluded_record_counts,
    }


def get_pending_actions_enriched(snapshot: DatabaseSnapshot) -> pd.DataFrame:
    """Join strictly pending executions with decision rationale and risk assessments."""
    validated = (
        snapshot
        if snapshot.excluded_record_counts
        else filter_valid_snapshot(snapshot)
    )
    pending = filter_pending_executions(validated.executions)
    if pending.empty:
        return pending

    if not validated.decisions.empty:
        dec_cols = [
            "action_id",
            "reading_id",
            "assessment_id",
            "matched_rules_parsed",
            "rationale",
            "parameters_parsed",
        ]
        pending = pending.merge(
            validated.decisions[dec_cols],
            on="action_id",
            how="left",
        )

    if not validated.risk_assessments.empty and "assessment_id" in pending.columns:
        risk_cols = [
            "assessment_id",
            "risk_score",
            "risk_level",
            "estimated_failure_window",
        ]
        pending = pending.merge(
            validated.risk_assessments[risk_cols],
            on="assessment_id",
            how="left",
        )

    if "created_at_dt" in pending.columns:
        pending = pending.sort_values("created_at_dt", ascending=False)
    return pending.reset_index(drop=True)


def compute_ai_insight_metrics(ai_df: pd.DataFrame) -> dict[str, Any]:
    """Compute real NVIDIA Nemotron usage and reliability metrics strictly from SQLite."""
    if ai_df.empty:
        return {
            "total_requests": 0,
            "successful_count": 0,
            "failed_count": 0,
            "skipped_count": 0,
            "avg_latency_ms": None,
            "total_tokens": 0,
            "latest_available": False,
        }

    failure_statuses = {
        "auth_error",
        "rate_limited",
        "timeout",
        "connection_error",
        "api_error",
        "invalid_response",
        "missing_key",
    }
    skipped_statuses = {"skipped_normal", "disabled"}

    successful_count = int((ai_df["status"] == "success").sum())
    failed_count = int(ai_df["status"].isin(failure_statuses).sum())
    skipped_count = int(ai_df["status"].isin(skipped_statuses).sum())
    total_requests = successful_count + failed_count

    latencies = pd.to_numeric(ai_df["latency_ms"], errors="coerce").dropna()
    avg_latency = round(float(latencies.mean()), 1) if not latencies.empty else None

    tokens = pd.to_numeric(ai_df["total_tokens"], errors="coerce").fillna(0)
    total_tokens = int(tokens.sum())

    latest_available = bool(ai_df.iloc[0]["available"]) if len(ai_df) > 0 else False

    return {
        "total_requests": total_requests,
        "successful_count": successful_count,
        "failed_count": failed_count,
        "skipped_count": skipped_count,
        "avg_latency_ms": avg_latency,
        "total_tokens": total_tokens,
        "latest_available": latest_available,
    }
