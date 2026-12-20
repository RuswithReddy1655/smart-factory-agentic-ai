"""Isolated synthetic demonstration dataset and zero-network client for Public Demo Mode.

Security & isolation guarantees:
- Never connects to SQLite (no sqlite3 imports or file I/O).
- Never makes HTTP requests (no requests imports or backend calls).
- Never calls NVIDIA, n8n, or Slack.
- Contains zero secrets, API keys, webhook URLs, resume URLs, or private records.
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pandas as pd
import streamlit as st

from frontend.utils.api_client import APIResult
from frontend.utils.database import DatabaseSnapshot
from frontend.utils.formatting import safe_json_loads

_TRUTHY = frozenset({"1", "true", "yes", "on"})
_FALSY = frozenset({"0", "false", "no", "off"})
_STREAMLIT_CLOUD_MOUNT = Path("/mount/src")
_STREAMLIT_CLOUD_ENV_VARS = ("STREAMLIT_SHARING_MODE", "STREAMLIT_CLOUD", "IS_STREAMLIT_CLOUD")


def _parse_flag(value: Any) -> bool | None:
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    cleaned = str(value).strip().lower()
    if cleaned in _TRUTHY:
        return True
    if cleaned in _FALSY:
        return False
    return None


def is_streamlit_cloud() -> bool:
    """Detect Streamlit Community Cloud runtime without requiring .env or Secrets."""
    for env_key in _STREAMLIT_CLOUD_ENV_VARS:
        if os.getenv(env_key, "").strip():
            return True
    try:
        return _STREAMLIT_CLOUD_MOUNT.exists()
    except OSError:
        return False


def is_demo_mode() -> bool:
    """Determine whether the dashboard should run in isolated Public Demo Mode.

    Priority:
    1. Explicit env var DEMO_MODE / SMART_FACTORY_DEMO_MODE (supports true or false).
    2. Explicit Streamlit secret DEMO_MODE (supports true or false).
    3. Opt-in URL query parameter ?demo=true / ?demo=1.
    4. Automatic Public Demo Mode when deployed on Streamlit Community Cloud (/mount/src).
    5. Default: False (preserves private local mode with real SQLite + FastAPI).
    """
    for env_key in ("DEMO_MODE", "SMART_FACTORY_DEMO_MODE"):
        parsed = _parse_flag(os.getenv(env_key))
        if parsed is not None:
            return parsed

    try:
        parsed_secret = _parse_flag(st.secrets.get("DEMO_MODE"))
        if parsed_secret is not None:
            return parsed_secret
    except Exception:
        pass

    try:
        if _parse_flag(st.query_params.get("demo")) is True:
            return True
    except Exception:
        pass

    return is_streamlit_cloud()


class DemoAPIClient:
    """Drop-in zero-network replacement for FactoryAPIClient in Public Demo Mode."""

    def __init__(self, base_url: str = "demo://public-sandbox") -> None:
        self.base_url = base_url
        self.is_demo = True

    @staticmethod
    def _blocked(action: str) -> APIResult:
        return APIResult(
            ok=False,
            status_code=403,
            data=None,
            error=f"{action} is disabled in Public Demo Mode (synthetic data only).",
        )

    def health(self) -> APIResult:
        return APIResult(
            ok=False,
            status_code=None,
            data=None,
            error="Backend connectivity disabled in Public Demo Mode.",
        )

    def get_sensor_data(self, machine_id: str | None = None, limit: int = 50) -> APIResult:
        return self._blocked("Live sensor API")

    def simulate_machine(self, machine_id: str, scenario: str, seed: int | None = None) -> APIResult:
        return self._blocked("Live simulation API")

    def run_agents(self, **kwargs: Any) -> APIResult:
        return self._blocked("Live agent execution")

    def approve_action(self, action_id: str, reviewer: str = "", note: str = "") -> APIResult:
        return self._blocked("Real action approval")

    def reject_action(self, action_id: str, reviewer: str = "", note: str = "") -> APIResult:
        return self._blocked("Real action rejection")

    def get_ai_insights(self, **kwargs: Any) -> APIResult:
        return self._blocked("Live AI insights API")

    def get_ai_insight(self, insight_id: str) -> APIResult:
        return self._blocked("Live AI insight API")

    def get_workflow_status(self) -> APIResult:
        return APIResult(
            ok=False,
            status_code=None,
            data={
                "automation_status": "not_configured",
                "n8n_reachable": False,
                "webhook_configured": False,
                "pending_waits": 0,
                "latest_trigger": None,
                "recent_triggers": [],
                "approval_syncs": [],
            },
            error="n8n workflow integration is unavailable in Public Demo Mode.",
        )

    def trigger_workflow(self, **kwargs: Any) -> APIResult:
        return self._blocked("n8n workflow trigger")


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat()


def _normalize_df(df: pd.DataFrame, *, table: str) -> pd.DataFrame:
    result = df.copy()
    for col in ("timestamp", "created_at", "reviewed_at", "executed_at"):
        if col in result.columns:
            result[f"{col}_dt"] = pd.to_datetime(result[col], errors="coerce", utc=True)

    if table == "anomaly_reports":
        result["has_anomaly"] = result["has_anomaly"].astype(bool)
        result["anomalies_parsed"] = result["anomalies_json"].apply(lambda x: safe_json_loads(x, []))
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
        result["details_parsed"] = result["details_json"].apply(lambda x: safe_json_loads(x, {}))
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


def build_demo_snapshot() -> DatabaseSnapshot:
    """Create a fresh, realistic synthetic DatabaseSnapshot for all eight dashboard pages."""
    now = datetime.now(timezone.utc).replace(microsecond=0)

    # 3 realistic factory assets with 10 readings each (normal -> warning -> critical trajectories)
    mill_series = [
        (68.2, 2.3, 1492.0, "normal"),
        (70.5, 2.5, 1510.0, "normal"),
        (74.8, 3.1, 1560.0, "normal"),
        (79.1, 3.8, 1645.0, "normal"),
        (83.4, 4.6, 1735.0, "warning"),
        (86.9, 5.2, 1770.0, "warning"),
        (91.2, 6.1, 1812.0, "warning"),
        (96.4, 7.3, 1875.0, "critical"),
        (99.1, 8.1, 1910.0, "critical"),
        (101.4, 8.6, 1935.0, "critical"),
    ]
    lathe_series = [
        (59.0, 1.8, 1460.0, "normal"),
        (61.5, 2.0, 1480.0, "normal"),
        (64.2, 2.2, 1505.0, "normal"),
        (67.8, 2.6, 1525.0, "normal"),
        (71.4, 3.0, 1565.0, "normal"),
        (75.0, 3.4, 1610.0, "normal"),
        (78.6, 3.9, 1660.0, "normal"),
        (82.1, 4.4, 1715.0, "warning"),
        (84.5, 4.8, 1730.0, "warning"),
        (86.2, 5.1, 1740.0, "warning"),
    ]
    press_series = [
        (54.1, 1.3, 1445.0, "normal"),
        (55.4, 1.4, 1458.0, "normal"),
        (56.0, 1.5, 1462.0, "normal"),
        (57.2, 1.6, 1470.0, "normal"),
        (56.8, 1.5, 1468.0, "normal"),
        (57.9, 1.7, 1476.0, "normal"),
        (58.1, 1.6, 1480.0, "normal"),
        (57.6, 1.7, 1478.0, "normal"),
        (58.0, 1.8, 1482.0, "normal"),
        (58.4, 1.8, 1485.0, "normal"),
    ]

    readings_rows: list[dict[str, Any]] = []
    for machine_id, prefix, series in (
        ("CNC-MILL-01", "mill", mill_series),
        ("CNC-LATHE-02", "lathe", lathe_series),
        ("HYDRAULIC-PRESS-03", "press", press_series),
    ):
        for idx, (temp, vib, rpm, scen) in enumerate(series):
            ts = now - timedelta(minutes=(len(series) - idx) * 18)
            readings_rows.append(
                {
                    "reading_id": f"demo-rdg-{prefix}-{idx + 1:02d}",
                    "machine_id": machine_id,
                    "timestamp": _iso(ts),
                    "temperature": temp,
                    "vibration": vib,
                    "rpm": rpm,
                    "scenario": scen,
                }
            )

    # Anomaly reports (normal, warning, critical)
    anomaly_rows = [
        {
            "report_id": "demo-anm-01",
            "reading_id": "demo-rdg-mill-10",
            "machine_id": "CNC-MILL-01",
            "timestamp": _iso(now - timedelta(minutes=18)),
            "has_anomaly": 1,
            "status": "critical",
            "anomaly_count": 3,
            "anomalies_json": json.dumps([
                {"metric": "temperature", "value": 101.4, "severity": "critical", "threshold": 95.0},
                {"metric": "vibration", "value": 8.6, "severity": "critical", "threshold": 7.0},
                {"metric": "rpm", "value": 1935.0, "severity": "critical", "threshold": 1850.0},
            ]),
            "summary": "[DEMO] Critical spindle overheating (101.4°C), severe bearing vibration (8.6 mm/s), and overspeed (1935 RPM).",
        },
        {
            "report_id": "demo-anm-02",
            "reading_id": "demo-rdg-mill-09",
            "machine_id": "CNC-MILL-01",
            "timestamp": _iso(now - timedelta(minutes=36)),
            "has_anomaly": 1,
            "status": "critical",
            "anomaly_count": 3,
            "anomalies_json": json.dumps([
                {"metric": "temperature", "value": 99.1, "severity": "critical", "threshold": 95.0},
                {"metric": "vibration", "value": 8.1, "severity": "critical", "threshold": 7.0},
                {"metric": "rpm", "value": 1910.0, "severity": "critical", "threshold": 1850.0},
            ]),
            "summary": "[DEMO] Escalating thermal and vibration excursion across all primary CNC-MILL-01 sensors.",
        },
        {
            "report_id": "demo-anm-03",
            "reading_id": "demo-rdg-lathe-10",
            "machine_id": "CNC-LATHE-02",
            "timestamp": _iso(now - timedelta(minutes=18)),
            "has_anomaly": 1,
            "status": "warning",
            "anomaly_count": 3,
            "anomalies_json": json.dumps([
                {"metric": "temperature", "value": 86.2, "severity": "warning", "threshold": 80.0},
                {"metric": "vibration", "value": 5.1, "severity": "warning", "threshold": 4.0},
                {"metric": "rpm", "value": 1740.0, "severity": "warning", "threshold": 1700.0},
            ]),
            "summary": "[DEMO] Moderate chuck bearing warming (86.2°C) and vibration rise (5.1 mm/s) on CNC-LATHE-02.",
        },
        {
            "report_id": "demo-anm-04",
            "reading_id": "demo-rdg-mill-06",
            "machine_id": "CNC-MILL-01",
            "timestamp": _iso(now - timedelta(minutes=90)),
            "has_anomaly": 1,
            "status": "warning",
            "anomaly_count": 2,
            "anomalies_json": json.dumps([
                {"metric": "temperature", "value": 86.9, "severity": "warning", "threshold": 80.0},
                {"metric": "vibration", "value": 5.2, "severity": "warning", "threshold": 4.0},
            ]),
            "summary": "[DEMO] Early-stage thermal drift and elevated vibration prior to critical escalation.",
        },
        {
            "report_id": "demo-anm-05",
            "reading_id": "demo-rdg-press-10",
            "machine_id": "HYDRAULIC-PRESS-03",
            "timestamp": _iso(now - timedelta(minutes=18)),
            "has_anomaly": 0,
            "status": "normal",
            "anomaly_count": 0,
            "anomalies_json": "[]",
            "summary": "[DEMO] All HYDRAULIC-PRESS-03 sensors operating cleanly within nominal bounds.",
        },
    ]

    # Transparent rule-based risk assessments matching backend PredictiveAgent bands
    risk_rows = [
        {
            "assessment_id": "demo-rsk-01",
            "reading_id": "demo-rdg-mill-10",
            "report_id": "demo-anm-01",
            "machine_id": "CNC-MILL-01",
            "timestamp": _iso(now - timedelta(minutes=18)),
            "risk_score": 92.5,
            "risk_level": "critical",
            "estimated_failure_window": "Imminent (< 2 hours)",
            "score_breakdown_json": json.dumps({
                "temperature": 36.0,
                "vibration": 31.5,
                "rpm": 15.0,
                "compound_anomalies": 10.0,
            }),
            "recommendations_json": json.dumps([
                "Request immediate operator authorization for controlled emergency shutdown.",
                "Inspect spindle bearing lubrication, coolant flow rate, and thermal sensor calibration.",
                "Perform vibration FFT diagnostics before restarting production.",
            ]),
            "summary": "[DEMO] Compound critical thermal + vibration + overspeed risk detected.",
        },
        {
            "assessment_id": "demo-rsk-02",
            "reading_id": "demo-rdg-mill-09",
            "report_id": "demo-anm-02",
            "machine_id": "CNC-MILL-01",
            "timestamp": _iso(now - timedelta(minutes=36)),
            "risk_score": 86.0,
            "risk_level": "critical",
            "estimated_failure_window": "Imminent (< 4 hours)",
            "score_breakdown_json": json.dumps({
                "temperature": 33.5,
                "vibration": 29.0,
                "rpm": 13.5,
                "compound_anomalies": 10.0,
            }),
            "recommendations_json": json.dumps([
                "Pause high-load cutting cycle and escalate to shift supervisor.",
                "Verify coolant pump pressure and inspect toolholder runout.",
            ]),
            "summary": "[DEMO] High failure probability following sustained critical sensor readings.",
        },
        {
            "assessment_id": "demo-rsk-03",
            "reading_id": "demo-rdg-lathe-10",
            "report_id": "demo-anm-03",
            "machine_id": "CNC-LATHE-02",
            "timestamp": _iso(now - timedelta(minutes=18)),
            "risk_score": 52.0,
            "risk_level": "medium",
            "estimated_failure_window": "24 – 72 hours",
            "score_breakdown_json": json.dumps({
                "temperature": 19.0,
                "vibration": 18.0,
                "rpm": 9.0,
                "compound_anomalies": 6.0,
            }),
            "recommendations_json": json.dumps([
                "Throttle feed rate by 15% and schedule bearing inspection during next shift changeover.",
                "Monitor temperature trend over the next 2 hours.",
            ]),
            "summary": "[DEMO] Elevated warning-band wear signature on CNC-LATHE-02.",
        },
        {
            "assessment_id": "demo-rsk-04",
            "reading_id": "demo-rdg-mill-06",
            "report_id": "demo-anm-04",
            "machine_id": "CNC-MILL-01",
            "timestamp": _iso(now - timedelta(minutes=90)),
            "risk_score": 44.5,
            "risk_level": "medium",
            "estimated_failure_window": "48 – 96 hours",
            "score_breakdown_json": json.dumps({
                "temperature": 18.5,
                "vibration": 17.0,
                "rpm": 3.0,
                "compound_anomalies": 6.0,
            }),
            "recommendations_json": json.dumps([
                "Schedule preventive coolant flush and bearing lubrication check.",
            ]),
            "summary": "[DEMO] Earlier warning-level risk assessment before escalation.",
        },
        {
            "assessment_id": "demo-rsk-05",
            "reading_id": "demo-rdg-press-10",
            "report_id": "demo-anm-05",
            "machine_id": "HYDRAULIC-PRESS-03",
            "timestamp": _iso(now - timedelta(minutes=18)),
            "risk_score": 11.5,
            "risk_level": "low",
            "estimated_failure_window": "> 30 days",
            "score_breakdown_json": json.dumps({
                "temperature": 4.5,
                "vibration": 4.0,
                "rpm": 3.0,
                "compound_anomalies": 0.0,
            }),
            "recommendations_json": json.dumps([
                "Continue routine telemetry monitoring and standard PM schedule.",
            ]),
            "summary": "[DEMO] Healthy operating baseline across HYDRAULIC-PRESS-03.",
        },
    ]

    # Decisions (matching backend DecisionAgent structure)
    decision_rows = [
        {
            "action_id": "demo-act-pending-01",
            "reading_id": "demo-rdg-mill-10",
            "assessment_id": "demo-rsk-01",
            "machine_id": "CNC-MILL-01",
            "timestamp": _iso(now - timedelta(minutes=18)),
            "decision_type": "emergency_shutdown",
            "priority": "critical",
            "requires_approval": 1,
            "auto_executable": 0,
            "recommended_action": "[DEMO] Initiate controlled emergency spindle shutdown & lock out CNC-MILL-01.",
            "rationale": "Rule-based score 92.5/100 with simultaneous critical temperature (101.4°C), vibration (8.6 mm/s), and overspeed (1935 RPM).",
            "matched_rules_json": json.dumps(["CRITICAL_RISK_SCORE", "TEMP_CRITICAL", "VIB_CRITICAL", "REQUIRE_HUMAN_APPROVAL"]),
            "parameters_json": json.dumps({"simulated": True, "shutdown_mode": "controlled"}),
        },
        {
            "action_id": "demo-act-pending-02",
            "reading_id": "demo-rdg-mill-09",
            "assessment_id": "demo-rsk-02",
            "machine_id": "CNC-MILL-01",
            "timestamp": _iso(now - timedelta(minutes=36)),
            "decision_type": "emergency_shutdown",
            "priority": "critical",
            "requires_approval": 1,
            "auto_executable": 0,
            "recommended_action": "[DEMO] Halt machining cycle and dispatch maintenance inspection (awaiting registration demo example).",
            "rationale": "Sustained critical risk 86.0/100 requires human sign-off before execution.",
            "matched_rules_json": json.dumps(["CRITICAL_RISK_SCORE", "REQUIRE_HUMAN_APPROVAL"]),
            "parameters_json": json.dumps({"simulated": True}),
        },
        {
            "action_id": "demo-act-approved-01",
            "reading_id": "demo-rdg-mill-08",
            "assessment_id": "demo-rsk-02",
            "machine_id": "CNC-MILL-01",
            "timestamp": _iso(now - timedelta(hours=2)),
            "decision_type": "emergency_shutdown",
            "priority": "critical",
            "requires_approval": 1,
            "auto_executable": 0,
            "recommended_action": "[DEMO] Pause CNC-MILL-01 spindle and execute coolant recovery check.",
            "rationale": "Critical spike confirmed in synthetic history; approved by demo supervisor.",
            "matched_rules_json": json.dumps(["TEMP_CRITICAL", "REQUIRE_HUMAN_APPROVAL"]),
            "parameters_json": json.dumps({"simulated": True}),
        },
        {
            "action_id": "demo-act-rejected-01",
            "reading_id": "demo-rdg-mill-07",
            "assessment_id": "demo-rsk-04",
            "machine_id": "CNC-MILL-01",
            "timestamp": _iso(now - timedelta(hours=3)),
            "decision_type": "emergency_shutdown",
            "priority": "critical",
            "requires_approval": 1,
            "auto_executable": 0,
            "recommended_action": "[DEMO] Emergency stop requested after transient spike.",
            "rationale": "Rejected in demo history pending sensor recalibration verification.",
            "matched_rules_json": json.dumps(["TEMP_CRITICAL", "REQUIRE_HUMAN_APPROVAL"]),
            "parameters_json": json.dumps({"simulated": True}),
        },
        {
            "action_id": "demo-act-auto-01",
            "reading_id": "demo-rdg-lathe-10",
            "assessment_id": "demo-rsk-03",
            "machine_id": "CNC-LATHE-02",
            "timestamp": _iso(now - timedelta(minutes=18)),
            "decision_type": "throttle_and_inspect",
            "priority": "medium",
            "requires_approval": 0,
            "auto_executable": 1,
            "recommended_action": "[DEMO] Throttle spindle feed by 15% and schedule inspection.",
            "rationale": "Warning-band risk (52.0/100) allows safe automated throttling without shutdown.",
            "matched_rules_json": json.dumps(["WARNING_MULTI_METRIC", "AUTO_SAFE_ACTION"]),
            "parameters_json": json.dumps({"simulated": True, "throttle_pct": 15}),
        },
        {
            "action_id": "demo-act-auto-02",
            "reading_id": "demo-rdg-press-10",
            "assessment_id": "demo-rsk-05",
            "machine_id": "HYDRAULIC-PRESS-03",
            "timestamp": _iso(now - timedelta(minutes=18)),
            "decision_type": "continue_monitoring",
            "priority": "low",
            "requires_approval": 0,
            "auto_executable": 1,
            "recommended_action": "[DEMO] Continue nominal operation and automated telemetry monitoring.",
            "rationale": "Risk 11.5/100 is well below warning threshold.",
            "matched_rules_json": json.dumps(["NORMAL_OPERATION"]),
            "parameters_json": json.dumps({"simulated": True}),
        },
    ]

    # Executions (pending, approved, rejected, auto-executed)
    execution_rows = [
        {
            "execution_id": "demo-exec-01",
            "action_id": "demo-act-pending-01",
            "machine_id": "CNC-MILL-01",
            "decision_type": "emergency_shutdown",
            "priority": "critical",
            "recommended_action": "[DEMO] Initiate controlled emergency spindle shutdown & lock out CNC-MILL-01.",
            "requires_approval": 1,
            "status": "pending_approval",
            "executed": 0,
            "reviewed_by": None,
            "review_note": None,
            "message": "[DEMO] Held in pending_approval — simulated Wait node active (real actions disabled in demo mode).",
            "created_at": _iso(now - timedelta(minutes=18)),
            "reviewed_at": None,
            "executed_at": None,
        },
        {
            "execution_id": "demo-exec-02",
            "action_id": "demo-act-pending-02",
            "machine_id": "CNC-MILL-01",
            "decision_type": "emergency_shutdown",
            "priority": "critical",
            "recommended_action": "[DEMO] Halt machining cycle and dispatch maintenance inspection (awaiting registration demo example).",
            "requires_approval": 1,
            "status": "pending_approval",
            "executed": 0,
            "reviewed_by": None,
            "review_note": None,
            "message": "[DEMO] Example action demonstrating blocked state while awaiting n8n Wait registration.",
            "created_at": _iso(now - timedelta(minutes=36)),
            "reviewed_at": None,
            "executed_at": None,
        },
        {
            "execution_id": "demo-exec-03",
            "action_id": "demo-act-approved-01",
            "machine_id": "CNC-MILL-01",
            "decision_type": "emergency_shutdown",
            "priority": "critical",
            "recommended_action": "[DEMO] Pause CNC-MILL-01 spindle and execute coolant recovery check.",
            "requires_approval": 1,
            "status": "approved_and_executed",
            "executed": 1,
            "reviewed_by": "demo_supervisor",
            "review_note": "[DEMO] Approved simulated shutdown after reviewing thermal trend.",
            "message": "[DEMO] Simulated emergency shutdown completed following human authorization.",
            "created_at": _iso(now - timedelta(hours=2)),
            "reviewed_at": _iso(now - timedelta(hours=1, minutes=52)),
            "executed_at": _iso(now - timedelta(hours=1, minutes=52)),
        },
        {
            "execution_id": "demo-exec-04",
            "action_id": "demo-act-rejected-01",
            "machine_id": "CNC-MILL-01",
            "decision_type": "emergency_shutdown",
            "priority": "critical",
            "recommended_action": "[DEMO] Emergency stop requested after transient spike.",
            "requires_approval": 1,
            "status": "rejected",
            "executed": 0,
            "reviewed_by": "demo_engineer",
            "review_note": "[DEMO] Rejected — transient spike resolved; scheduled sensor check instead.",
            "message": "[DEMO] Action rejected by operator; never executed.",
            "created_at": _iso(now - timedelta(hours=3)),
            "reviewed_at": _iso(now - timedelta(hours=2, minutes=54)),
            "executed_at": None,
        },
        {
            "execution_id": "demo-exec-05",
            "action_id": "demo-act-auto-01",
            "machine_id": "CNC-LATHE-02",
            "decision_type": "throttle_and_inspect",
            "priority": "medium",
            "recommended_action": "[DEMO] Throttle spindle feed by 15% and schedule inspection.",
            "requires_approval": 0,
            "status": "executed",
            "executed": 1,
            "reviewed_by": None,
            "review_note": None,
            "message": "[DEMO] Safe automated 15% feed throttle executed in simulation.",
            "created_at": _iso(now - timedelta(minutes=18)),
            "reviewed_at": None,
            "executed_at": _iso(now - timedelta(minutes=17)),
        },
        {
            "execution_id": "demo-exec-06",
            "action_id": "demo-act-auto-02",
            "machine_id": "HYDRAULIC-PRESS-03",
            "decision_type": "continue_monitoring",
            "priority": "low",
            "recommended_action": "[DEMO] Continue nominal operation and automated telemetry monitoring.",
            "requires_approval": 0,
            "status": "executed",
            "executed": 1,
            "reviewed_by": None,
            "review_note": None,
            "message": "[DEMO] Normal telemetry confirmed; monitoring continued automatically.",
            "created_at": _iso(now - timedelta(minutes=18)),
            "reviewed_at": None,
            "executed_at": _iso(now - timedelta(minutes=18)),
        },
    ]

    # Synthetic workflow approval correlation records (NO resume_url column anywhere!)
    workflow_rows = [
        {
            "action_id": "demo-act-pending-01",
            "trigger_id": "demo-wf-1001",
            "execution_id": "demo-n8n-1001",
            "has_resume_callback": 1,
            "workflow_sync_status": "waiting_for_approval",
            "decision": None,
            "last_http_status": 200,
            "last_error": None,
            "created_at": _iso(now - timedelta(minutes=18)),
            "updated_at": _iso(now - timedelta(minutes=17)),
            "resumed_at": None,
        },
        {
            "action_id": "demo-act-pending-02",
            "trigger_id": "demo-wf-1002",
            "execution_id": None,
            "has_resume_callback": 0,
            "workflow_sync_status": "unlinked",
            "decision": None,
            "last_http_status": None,
            "last_error": None,
            "created_at": _iso(now - timedelta(minutes=36)),
            "updated_at": _iso(now - timedelta(minutes=36)),
            "resumed_at": None,
        },
        {
            "action_id": "demo-act-approved-01",
            "trigger_id": "demo-wf-0998",
            "execution_id": "demo-n8n-0998",
            "has_resume_callback": 1,
            "workflow_sync_status": "resumed_approved",
            "decision": "approve",
            "last_http_status": 200,
            "last_error": None,
            "created_at": _iso(now - timedelta(hours=2)),
            "updated_at": _iso(now - timedelta(hours=1, minutes=52)),
            "resumed_at": _iso(now - timedelta(hours=1, minutes=52)),
        },
        {
            "action_id": "demo-act-rejected-01",
            "trigger_id": "demo-wf-0995",
            "execution_id": "demo-n8n-0995",
            "has_resume_callback": 1,
            "workflow_sync_status": "resumed_rejected",
            "decision": "reject",
            "last_http_status": 200,
            "last_error": None,
            "created_at": _iso(now - timedelta(hours=3)),
            "updated_at": _iso(now - timedelta(hours=2, minutes=54)),
            "resumed_at": _iso(now - timedelta(hours=2, minutes=54)),
        },
    ]

    # Sample synthetic AI insights (explicitly labeled as demo sample, NOT live NVIDIA calls)
    ai_rows = [
        {
            "insight_id": "demo-ai-01",
            "reading_id": "demo-rdg-mill-10",
            "report_id": "demo-anm-01",
            "assessment_id": "demo-rsk-01",
            "action_id": "demo-act-pending-01",
            "machine_id": "CNC-MILL-01",
            "source": "demo_synthetic_sample",
            "model": "nvidia/nemotron-3.5-super-vl-120b-a12b (demo sample)",
            "status": "success",
            "available": 1,
            "failure_explanation": (
                "[DEMO SAMPLE] Simultaneous elevation in spindle temperature (101.4°C), "
                "vibration (8.6 mm/s), and overspeed (1935 RPM) is consistent with progressive "
                "spindle bearing wear compounded by reduced coolant heat rejection."
            ),
            "likely_causes_json": json.dumps([
                "Degraded angular-contact spindle bearing race or insufficient lubrication.",
                "Restricted coolant nozzle flow causing localized thermal runaway.",
                "Imbalanced toolholder amplifying harmonic vibration above 1850 RPM.",
            ]),
            "preventive_recommendations_json": json.dumps([
                "Schedule controlled teardown to inspect spindle bearings and grease condition.",
                "Flush coolant lines and verify pump pressure differential.",
                "Re-balance toolholder assembly and re-run baseline vibration capture.",
            ]),
            "confidence_note": "Synthetic demo advisory sample — live NVIDIA Nemotron API is disabled in Public Demo Mode.",
            "latency_ms": 1420.5,
            "prompt_tokens": 318,
            "completion_tokens": 184,
            "total_tokens": 502,
            "error_message": None,
            "created_at": _iso(now - timedelta(minutes=17)),
        },
        {
            "insight_id": "demo-ai-02",
            "reading_id": "demo-rdg-lathe-10",
            "report_id": "demo-anm-03",
            "assessment_id": "demo-rsk-03",
            "action_id": "demo-act-auto-01",
            "machine_id": "CNC-LATHE-02",
            "source": "demo_synthetic_sample",
            "model": "nvidia/nemotron-3.5-super-vl-120b-a12b (demo sample)",
            "status": "success",
            "available": 1,
            "failure_explanation": (
                "[DEMO SAMPLE] Mild chuck-side thermal and vibration drift suggests early "
                "alignment wear or increased cutting load rather than imminent failure."
            ),
            "likely_causes_json": json.dumps([
                "Minor spindle-to-tailstock misalignment after recent changeover.",
                "Dull cutting insert increasing radial deflection and friction heat.",
            ]),
            "preventive_recommendations_json": json.dumps([
                "Inspect and index cutting insert at next planned stop.",
                "Verify chuck clamping pressure and concentricity.",
            ]),
            "confidence_note": "Synthetic demo advisory sample — live NVIDIA Nemotron API is disabled in Public Demo Mode.",
            "latency_ms": 1185.0,
            "prompt_tokens": 274,
            "completion_tokens": 142,
            "total_tokens": 416,
            "error_message": None,
            "created_at": _iso(now - timedelta(minutes=17)),
        },
        {
            "insight_id": "demo-ai-03",
            "reading_id": "demo-rdg-press-10",
            "report_id": "demo-anm-05",
            "assessment_id": "demo-rsk-05",
            "action_id": "demo-act-auto-02",
            "machine_id": "HYDRAULIC-PRESS-03",
            "source": "demo_synthetic_sample",
            "model": "nvidia/nemotron-3.5-super-vl-120b-a12b (demo sample)",
            "status": "skipped_normal",
            "available": 0,
            "failure_explanation": "",
            "likely_causes_json": "[]",
            "preventive_recommendations_json": "[]",
            "confidence_note": "Skipped automatically for normal readings (demo example).",
            "latency_ms": None,
            "prompt_tokens": 0,
            "completion_tokens": 0,
            "total_tokens": 0,
            "error_message": None,
            "created_at": _iso(now - timedelta(minutes=18)),
        },
    ]

    # Synthetic audit log trail
    audit_rows = [
        {
            "log_id": "demo-log-01",
            "timestamp": _iso(now - timedelta(minutes=17)),
            "event_type": "n8n_wait_registered",
            "machine_id": "CNC-MILL-01",
            "action_id": "demo-act-pending-01",
            "details_json": json.dumps({"demo": True, "workflow_sync_status": "waiting_for_approval", "has_resume_callback": True}),
        },
        {
            "log_id": "demo-log-02",
            "timestamp": _iso(now - timedelta(minutes=18)),
            "event_type": "orchestration_run",
            "machine_id": "CNC-MILL-01",
            "action_id": "demo-act-pending-01",
            "details_json": json.dumps({"demo": True, "scenario": "critical", "requires_approval": True}),
        },
        {
            "log_id": "demo-log-03",
            "timestamp": _iso(now - timedelta(minutes=18)),
            "event_type": "orchestration_run",
            "machine_id": "CNC-LATHE-02",
            "action_id": "demo-act-auto-01",
            "details_json": json.dumps({"demo": True, "scenario": "warning", "auto_executed": True}),
        },
        {
            "log_id": "demo-log-04",
            "timestamp": _iso(now - timedelta(hours=1, minutes=52)),
            "event_type": "action_approved",
            "machine_id": "CNC-MILL-01",
            "action_id": "demo-act-approved-01",
            "details_json": json.dumps({"demo": True, "reviewer": "demo_supervisor", "simulated": True}),
        },
        {
            "log_id": "demo-log-05",
            "timestamp": _iso(now - timedelta(hours=2, minutes=54)),
            "event_type": "action_rejected",
            "machine_id": "CNC-MILL-01",
            "action_id": "demo-act-rejected-01",
            "details_json": json.dumps({"demo": True, "reviewer": "demo_engineer", "executed": False}),
        },
    ]

    return DatabaseSnapshot(
        connected=True,
        db_path="IN-MEMORY SYNTHETIC DEMO DATASET (No SQLite Connected)",
        tables_found=[
            "sensor_readings",
            "anomaly_reports",
            "risk_assessments",
            "decisions",
            "executions",
            "audit_logs",
            "ai_insights",
            "workflow_approvals",
        ],
        sensor_readings=_normalize_df(pd.DataFrame(readings_rows), table="sensor_readings"),
        anomaly_reports=_normalize_df(pd.DataFrame(anomaly_rows), table="anomaly_reports"),
        risk_assessments=_normalize_df(pd.DataFrame(risk_rows), table="risk_assessments"),
        decisions=_normalize_df(pd.DataFrame(decision_rows), table="decisions"),
        executions=_normalize_df(pd.DataFrame(execution_rows), table="executions"),
        audit_logs=_normalize_df(pd.DataFrame(audit_rows), table="audit_logs"),
        ai_insights=_normalize_df(pd.DataFrame(ai_rows), table="ai_insights"),
        workflow_approvals=_normalize_df(pd.DataFrame(workflow_rows), table="workflow_approvals"),
    )


def get_session_demo_snapshot() -> DatabaseSnapshot:
    """Return the per-session synthetic demo snapshot, initializing once per session."""
    if "demo_snapshot" not in st.session_state:
        st.session_state["demo_snapshot"] = build_demo_snapshot()
    return st.session_state["demo_snapshot"]


def reset_session_demo_snapshot() -> DatabaseSnapshot:
    """Reset the temporary session-state demo dataset back to initial sample examples."""
    snap = build_demo_snapshot()
    st.session_state["demo_snapshot"] = snap
    return snap


def preview_demo_decision(
    *,
    action_id: str,
    decision: str,
    reviewer: str = "demo_visitor",
    note: str = "Simulated preview in browser session state",
) -> None:
    """Apply a temporary session-state-only approval/rejection preview (never calls backend/DB)."""
    snap = get_session_demo_snapshot()
    execs = snap.executions.copy()
    mask = execs["action_id"] == action_id
    if not mask.any():
        return
    now_iso = _iso(datetime.now(timezone.utc).replace(microsecond=0))
    now_dt = pd.to_datetime(now_iso, utc=True)

    is_approve = decision == "approve"
    execs.loc[mask, "status"] = "approved_and_executed" if is_approve else "rejected"
    execs.loc[mask, "executed"] = bool(is_approve)
    execs.loc[mask, "reviewed_by"] = reviewer.strip() or "demo_visitor"
    execs.loc[mask, "review_note"] = f"[DEMO SESSION PREVIEW] {note}".strip()
    execs.loc[mask, "reviewed_at"] = now_iso
    execs.loc[mask, "reviewed_at_dt"] = now_dt
    if is_approve:
        execs.loc[mask, "executed_at"] = now_iso
        execs.loc[mask, "executed_at_dt"] = now_dt
        execs.loc[mask, "message"] = "[DEMO PREVIEW] Session-only simulated approval (no backend/DB touched)."
    else:
        execs.loc[mask, "message"] = "[DEMO PREVIEW] Session-only simulated rejection (never executed)."

    wf = snap.workflow_approvals.copy()
    wf_mask = wf["action_id"] == action_id
    if wf_mask.any():
        wf.loc[wf_mask, "workflow_sync_status"] = "resumed_approved" if is_approve else "resumed_rejected"
        wf.loc[wf_mask, "decision"] = "approve" if is_approve else "reject"
        wf.loc[wf_mask, "resumed_at"] = now_iso
        wf.loc[wf_mask, "updated_at"] = now_iso

    st.session_state["demo_snapshot"] = DatabaseSnapshot(
        connected=snap.connected,
        db_path=snap.db_path,
        tables_found=list(snap.tables_found),
        sensor_readings=snap.sensor_readings,
        anomaly_reports=snap.anomaly_reports,
        risk_assessments=snap.risk_assessments,
        decisions=snap.decisions,
        executions=execs,
        audit_logs=snap.audit_logs,
        ai_insights=snap.ai_insights,
        workflow_approvals=wf,
    )
