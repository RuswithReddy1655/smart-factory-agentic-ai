"""Tests for frontend read-only database loader, KPI math, charts, and API client."""

from __future__ import annotations

import socket
import tempfile
import threading
import time
import unittest
from pathlib import Path

import requests
import uvicorn

from backend.agents.orchestration_agent import OrchestrationAgent
from backend.config import NvidiaConfig
from backend.database import Database
from backend.main import create_app
from backend.models import ScenarioType
from backend.services.nvidia_service import NvidiaMaintenanceService
from backend.simulator.machine_simulator import MachineSimulator
from frontend.components.charts import (
    create_action_status_chart,
    create_cnc_digital_twin_figure,
    create_health_distribution_donut,
    create_health_gauge,
    create_priority_bar_chart,
    create_risk_breakdown_chart,
    create_risk_gauge,
    create_risk_history_chart,
    create_sensor_trend_chart,
)
from frontend.utils.api_client import FactoryAPIClient
from frontend.utils.database import (
    FactoryDataLoader,
    compute_health_score,
    compute_machine_latest_status,
    compute_overview_kpis,
    filter_pending_executions,
    filter_valid_snapshot,
    get_pending_actions_enriched,
    is_valid_machine_id,
)
from frontend.utils.formatting import classify_metric_status, format_timestamp, render_badge


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class TestFrontendDataLayer(unittest.TestCase):
    def test_missing_database_handled_gracefully(self) -> None:
        loader = FactoryDataLoader(db_path="/tmp/definitely_missing_sf_test_db.sqlite")
        snapshot = loader.load_snapshot()
        self.assertFalse(snapshot.connected)
        self.assertIsNotNone(snapshot.error)

    def test_empty_database_kpis_are_zero_or_none(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "empty.db"
            Database(db_path=db_path)  # creates empty schema
            snapshot = FactoryDataLoader(db_path=db_path).load_snapshot()
            self.assertTrue(snapshot.connected)
            self.assertTrue(snapshot.is_empty)
            kpis = compute_overview_kpis(snapshot)
            self.assertEqual(kpis["total_machines"], 0)
            self.assertEqual(kpis["total_readings"], 0)
            self.assertEqual(kpis["pending_approvals"], 0)
            self.assertIsNone(kpis["average_risk_score"])
            self.assertIsNone(kpis["factory_health_score"])
            self.assertTrue(get_pending_actions_enriched(snapshot).empty)

    def test_populated_database_readonly_kpis_and_enrichment(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "pop.db"
            db = Database(db_path=db_path)
            sim = MachineSimulator()
            orch = OrchestrationAgent(db=db)

            orch.run_pipeline(sim.generate_reading(ScenarioType.NORMAL, machine_id="M-01", seed=1))
            orch.run_pipeline(sim.generate_reading(ScenarioType.WARNING, machine_id="M-02", seed=2))
            crit = orch.run_pipeline(sim.generate_reading(ScenarioType.CRITICAL, machine_id="M-03", seed=3))

            snapshot = FactoryDataLoader(db_path=db_path).load_snapshot()
            self.assertTrue(snapshot.connected)
            self.assertFalse(snapshot.is_empty)

            kpis = compute_overview_kpis(snapshot)
            self.assertEqual(kpis["total_machines"], 3)
            self.assertEqual(kpis["operational_machines"], 1)
            self.assertEqual(kpis["warning_machines"], 1)
            self.assertEqual(kpis["critical_machines"], 1)
            self.assertEqual(kpis["total_readings"], 3)
            self.assertEqual(kpis["pending_approvals"], 1)
            self.assertIsNotNone(kpis["average_risk_score"])
            self.assertIsNotNone(kpis["factory_health_score"])

            pending = get_pending_actions_enriched(snapshot)
            self.assertEqual(len(pending), 1)
            self.assertEqual(pending.iloc[0]["action_id"], crit.decision.action_id)
            self.assertIsNotNone(pending.iloc[0]["risk_score"])
            self.assertIn("RULE_CRITICAL_TEMPERATURE", pending.iloc[0]["matched_rules_parsed"])

            # Verify chart builders work on real dataframes without errors
            self.assertIsNotNone(create_health_gauge(kpis["factory_health_score"]))
            self.assertIsNotNone(create_health_gauge(None))
            self.assertIsNotNone(create_health_distribution_donut(1, 1, 1))
            self.assertIsNotNone(create_risk_gauge(88.5, "critical"))
            self.assertIsNotNone(create_sensor_trend_chart(snapshot.sensor_readings, "temperature", "T", "°C", "#f97316", 80, 95))
            self.assertIsNotNone(create_risk_history_chart(snapshot.risk_assessments))
            self.assertIsNotNone(create_risk_breakdown_chart({"temperature": 30, "vibration": 25, "rpm": 12, "compound_anomalies": 10}))
            self.assertIsNotNone(create_action_status_chart(snapshot.executions))
            self.assertIsNotNone(create_priority_bar_chart(snapshot.executions))
            self.assertIsNotNone(
                create_cnc_digital_twin_figure("M-03", "critical", 104.0, 9.1, 1980.0, "critical", "critical", "critical", 94.0)
            )

    def test_formatting_helpers(self) -> None:
        self.assertEqual(classify_metric_status(65.0, 20.0, 80.0, 10.0, 95.0), "normal")
        self.assertEqual(classify_metric_status(85.0, 20.0, 80.0, 10.0, 95.0), "warning")
        self.assertEqual(classify_metric_status(102.0, 20.0, 80.0, 10.0, 95.0), "critical")
        self.assertEqual(classify_metric_status(None, 20.0, 80.0, 10.0, 95.0), "unknown")
        self.assertIn("UTC", format_timestamp("2026-12-20T02:27:39+00:00"))
        self.assertEqual(format_timestamp(None), "—")
        self.assertIn("Pending Approval", render_badge("pending_approval"))

    def test_api_client_handles_backend_disconnection(self) -> None:
        unused_port = _find_free_port()
        client = FactoryAPIClient(base_url=f"http://127.0.0.1:{unused_port}", timeout=1.0)
        res = client.health()
        self.assertFalse(res.ok)
        self.assertIsNone(res.status_code)
        self.assertIn("Cannot reach FastAPI backend", res.error or "")

    def test_api_client_end_to_end_approval_and_rejection_with_safety_gate(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "client_e2e.db"
            port = _find_free_port()
            app = create_app(
                db_path=db_path,
                nvidia_service=NvidiaMaintenanceService(config=NvidiaConfig(api_key="", enabled=False)),
            )
            config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning")
            server = uvicorn.Server(config)
            thread = threading.Thread(target=server.run, daemon=True)
            thread.start()

            base_url = f"http://127.0.0.1:{port}"
            try:
                for _ in range(50):
                    try:
                        if requests.get(f"{base_url}/health", timeout=0.5).status_code == 200:
                            break
                    except requests.RequestException:
                        time.sleep(0.05)

                client = FactoryAPIClient(base_url=base_url)

                # Normal scenario executes safely
                norm = client.run_agents(machine_id="CNC-T1", scenario="normal", seed=10)
                self.assertTrue(norm.ok)
                self.assertEqual(norm.data["execution"]["status"], "executed")

                # Warning scenario executes safe throttle
                warn = client.run_agents(machine_id="CNC-T2", scenario="warning", seed=11)
                self.assertTrue(warn.ok)
                self.assertEqual(warn.data["execution"]["status"], "executed")

                # Critical scenario MUST remain pending_approval (executed=False)
                crit1 = client.run_agents(machine_id="CNC-T3", scenario="critical", seed=12)
                self.assertTrue(crit1.ok)
                act1 = crit1.data["decision"]["action_id"]
                self.assertEqual(crit1.data["execution"]["status"], "pending_approval")
                self.assertFalse(crit1.data["execution"]["executed"])

                # Approve with exact dashboard payload semantics
                app_res = client.approve_action(act1)
                self.assertTrue(app_res.ok)
                self.assertEqual(app_res.data["status"], "approved_and_executed")
                self.assertTrue(app_res.data["executed"])
                self.assertEqual(app_res.data["reviewed_by"], "dashboard_operator")

                # Already-reviewed action cannot be reviewed again (409)
                dup = client.reject_action(act1)
                self.assertFalse(dup.ok)
                self.assertEqual(dup.status_code, 409)

                # Reject second critical action -> executed MUST stay False
                crit2 = client.run_agents(machine_id="CNC-T4", scenario="critical", seed=13)
                act2 = crit2.data["decision"]["action_id"]
                rej_res = client.reject_action(act2)
                self.assertTrue(rej_res.ok)
                self.assertEqual(rej_res.data["status"], "rejected")
                self.assertFalse(rej_res.data["executed"])
                self.assertEqual(rej_res.data["reviewed_by"], "dashboard_operator")
                self.assertEqual(rej_res.data["review_note"], "Reviewed from Smart Factory Dashboard")
            finally:
                server.should_exit = True
                thread.join(timeout=5.0)

    def test_invalid_machine_ids_are_excluded_without_mutating_db(self) -> None:
        for bad in ("critical", "CRITICAL", "warning", "normal", "test", "unknown", "", "   ", "bad id!", None):
            self.assertFalse(is_valid_machine_id(bad), f"Expected invalid: {bad!r}")
        for good in ("CNC-MILL-01", "M-01", "LATHE_2", "PRESS-A", "ROBOT01"):
            self.assertTrue(is_valid_machine_id(good), f"Expected valid: {good!r}")

        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "invalid_ids.db"
            db = Database(db_path=db_path)
            sim = MachineSimulator()
            orch = OrchestrationAgent(db=db)

            orch.run_pipeline(sim.generate_reading(ScenarioType.CRITICAL, machine_id="CNC-MILL-01", seed=1))
            orch.run_pipeline(sim.generate_reading(ScenarioType.CRITICAL, machine_id="critical", seed=2))

            raw = FactoryDataLoader(db_path=db_path).load_snapshot()
            validated = filter_valid_snapshot(raw)

            # Raw DB retains both records untouched
            self.assertEqual(len(raw.sensor_readings), 2)
            # Validated snapshot excludes 'critical' across all tables
            self.assertEqual(len(validated.sensor_readings), 1)
            self.assertEqual(len(validated.executions), 1)
            self.assertEqual(validated.excluded_machine_ids, ["critical"])
            self.assertEqual(validated.excluded_record_counts["sensor_readings"], 1)
            self.assertEqual(validated.excluded_record_counts["executions"], 1)

            kpis = compute_overview_kpis(validated)
            self.assertEqual(kpis["total_machines"], 1)
            self.assertEqual(kpis["critical_machines"], 1)
            self.assertEqual(kpis["pending_approvals"], 1)
            self.assertEqual(kpis["detected_anomalies"], 3)
            self.assertEqual(kpis["anomaly_report_count"], 1)

    def test_multiple_readings_for_single_machine_use_latest_status(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "multi.db"
            db = Database(db_path=db_path)
            sim = MachineSimulator()
            orch = OrchestrationAgent(db=db)

            # Older critical reading, newer normal reading on the SAME machine
            orch.run_pipeline(sim.generate_reading(ScenarioType.CRITICAL, machine_id="CNC-MILL-01", seed=10))
            time.sleep(0.02)
            orch.run_pipeline(sim.generate_reading(ScenarioType.WARNING, machine_id="CNC-MILL-01", seed=11))
            time.sleep(0.02)
            latest = orch.run_pipeline(sim.generate_reading(ScenarioType.NORMAL, machine_id="CNC-MILL-01", seed=12))

            snapshot = filter_valid_snapshot(FactoryDataLoader(db_path=db_path).load_snapshot())
            machine_df = compute_machine_latest_status(snapshot)
            kpis = compute_overview_kpis(snapshot)

            self.assertEqual(len(machine_df), 1)
            self.assertEqual(kpis["total_machines"], 1)
            self.assertEqual(kpis["operational_machines"], 1)
            self.assertEqual(kpis["warning_machines"], 0)
            self.assertEqual(kpis["critical_machines"], 0)
            self.assertEqual(machine_df.iloc[0]["reading_id"], latest.reading.reading_id)
            self.assertEqual(kpis["total_readings"], 3)
            # Anomalies sum across all 3 reports: 3 (crit) + 3 (warn) + 0 (norm) = 6; 2 reports with anomalies
            self.assertEqual(kpis["detected_anomalies"], 6)
            self.assertEqual(kpis["anomaly_report_count"], 2)

    def test_pending_approvals_exclude_reviewed_and_executed_actions(self) -> None:
        import pandas as pd

        df = pd.DataFrame(
            [
                {"action_id": "a1", "status": "pending_approval", "executed": False, "requires_approval": True},
                {"action_id": "a2", "status": "approved_and_executed", "executed": True, "requires_approval": True},
                {"action_id": "a3", "status": "rejected", "executed": False, "requires_approval": True},
                {"action_id": "a4", "status": "executed", "executed": True, "requires_approval": False},
                # Malformed edge cases must not be counted as pending
                {"action_id": "a5", "status": "pending_approval", "executed": True, "requires_approval": True},
                {"action_id": "a6", "status": "pending_approval", "executed": False, "requires_approval": False},
            ]
        )
        pending = filter_pending_executions(df)
        self.assertEqual(pending["action_id"].tolist(), ["a1"])

    def test_health_score_formula_and_consistency(self) -> None:
        import pandas as pd

        # Matches CNC-MILL-01 latest risk score 92.84 -> 100 - 92.84 = 7.16 -> 7.2%
        df_single = pd.DataFrame([{"machine_id": "CNC-MILL-01", "status": "critical", "risk_score": 92.84}])
        score, explanation = compute_health_score(df_single)
        self.assertEqual(score, 7.2)
        self.assertIn("7.2%", explanation)

        # Mixed fleet: 100-10=90, 100-50=50, fallback normal=100 -> mean=80.0
        df_mixed = pd.DataFrame(
            [
                {"machine_id": "M-1", "status": "normal", "risk_score": 10.0},
                {"machine_id": "M-2", "status": "warning", "risk_score": 50.0},
                {"machine_id": "M-3", "status": "normal", "risk_score": None},
            ]
        )
        score_mixed, _ = compute_health_score(df_mixed)
        self.assertEqual(score_mixed, 80.0)

        # Empty fleet -> None
        score_empty, _ = compute_health_score(pd.DataFrame())
        self.assertIsNone(score_empty)

    def test_donut_chart_omits_zero_slices_to_prevent_overlap(self) -> None:
        fig = create_health_distribution_donut(operational=0, warning=0, critical=1)
        pie_trace = fig.data[0]
        self.assertEqual(list(pie_trace.labels), ["Critical"])
        self.assertEqual(list(pie_trace.values), [1])
        self.assertEqual(pie_trace.textinfo, "none")
        # Summary annotation still shows all three states clearly below the chart
        annotation_texts = [a.text for a in fig.layout.annotations]
        self.assertTrue(any("Normal: 0" in t and "Critical: 1" in t for t in annotation_texts))


if __name__ == "__main__":
    unittest.main()
