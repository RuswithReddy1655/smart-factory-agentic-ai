"""Comprehensive Level 2B tests for ai_insights persistence, API, dashboard, and safety."""

from __future__ import annotations

import json
import socket
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import httpx2
import requests
import uvicorn
from openai import APITimeoutError

from backend.agents.orchestration_agent import OrchestrationAgent
from backend.config import NvidiaConfig
from backend.database import Database
from backend.main import create_app
from backend.models import (
    ActionStatus,
    AIInsight,
    AIInsightStatus,
    DecisionType,
    ScenarioType,
)
from backend.services.nvidia_service import NvidiaMaintenanceService
from backend.simulator.machine_simulator import MachineSimulator
from frontend.utils.api_client import FactoryAPIClient
from frontend.utils.database import (
    FactoryDataLoader,
    compute_ai_insight_metrics,
    filter_valid_snapshot,
)


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _make_mock_nvidia_service(
    payload: dict | None = None,
    side_effect: Exception | None = None,
) -> NvidiaMaintenanceService:
    client = MagicMock()
    if side_effect is not None:
        client.chat.completions.create.side_effect = side_effect
    else:
        content = json.dumps(
            payload
            or {
                "failure_explanation": "Bearing wear and thermal stress detected.",
                "likely_causes": ["Bearing fatigue", "Coolant blockage"],
                "preventive_recommendations": ["Inspect bearings", "Flush coolant"],
                "confidence_note": "AI advisory guidance only.",
            }
        )
        client.chat.completions.create.return_value = SimpleNamespace(
            choices=[
                SimpleNamespace(
                    message=SimpleNamespace(content=content),
                    finish_reason="stop",
                )
            ],
            usage=SimpleNamespace(
                prompt_tokens=150,
                completion_tokens=100,
                total_tokens=250,
            ),
        )
    cfg = NvidiaConfig(
        api_key="nvapi-mock-key-for-tests",
        model="nvidia/nemotron-3.5-super-vl-120b-a12b",
        enabled=True,
    )
    return NvidiaMaintenanceService(config=cfg, client=client)


class TestAIInsightsDatabase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmpdir.name) / "ai_test.db"
        self.db = Database(db_path=self.db_path)
        self.sim = MachineSimulator()

    def tearDown(self) -> None:
        self._tmpdir.cleanup()

    def test_table_creation_and_idempotent_initialization(self) -> None:
        # Calling initialize multiple times must not fail or drop data
        self.db.initialize()
        self.db.initialize()
        insight = self.db.save_ai_insight(
            AIInsight(
                machine_id="CNC-MILL-01",
                source="rule_based_fallback",
                status=AIInsightStatus.DISABLED,
                available=False,
            )
        )
        self.db.initialize()
        fetched = self.db.get_ai_insight(insight.insight_id)
        self.assertIsNotNone(fetched)
        self.assertEqual(fetched.machine_id, "CNC-MILL-01")

    def test_insert_retrieve_filter_and_optional_null_fields(self) -> None:
        # Standalone failed insight with all FK IDs NULL
        failed = self.db.save_ai_insight(
            AIInsight(
                machine_id="CNC-MILL-02",
                source="rule_based_fallback",
                status=AIInsightStatus.TIMEOUT,
                model="nvidia/nemotron-3.5-super-vl-120b-a12b",
                available=False,
                latency_ms=30000.0,
                error_summary="Timed out contacting endpoint",
            )
        )
        self.assertIsNone(failed.reading_id)
        self.assertIsNone(failed.action_id)

        # Full orchestrated success linked to reading/report/assessment/action
        orch = OrchestrationAgent(db=self.db, nvidia_service=_make_mock_nvidia_service())
        res = orch.run_pipeline(
            self.sim.generate_reading(ScenarioType.CRITICAL, machine_id="CNC-MILL-01", seed=42)
        )
        saved = res.ai_insight
        self.assertIsNotNone(saved)
        self.assertEqual(saved.reading_id, res.reading.reading_id)
        self.assertEqual(saved.report_id, res.anomaly_report.report_id)
        self.assertEqual(saved.assessment_id, res.risk_assessment.assessment_id)
        self.assertEqual(saved.action_id, res.decision.action_id)

        # Filters
        self.assertEqual(len(self.db.get_ai_insights()), 2)
        self.assertEqual(len(self.db.get_ai_insights(machine_id="CNC-MILL-01")), 1)
        self.assertEqual(len(self.db.get_ai_insights(status="timeout")), 1)
        self.assertEqual(len(self.db.get_ai_insights(reading_id=res.reading.reading_id)), 1)
        self.assertEqual(len(self.db.get_ai_insights(action_id=res.decision.action_id)), 1)
        self.assertEqual(self.db.get_ai_insights(machine_id="UNKNOWN-99"), [])

    def test_duplicate_request_handling_does_not_create_duplicates(self) -> None:
        orch = OrchestrationAgent(db=self.db, nvidia_service=_make_mock_nvidia_service())
        res = orch.run_pipeline(
            self.sim.generate_reading(ScenarioType.WARNING, machine_id="CNC-MILL-01", seed=5)
        )
        original = res.ai_insight

        # Re-inserting exact same insight_id returns original without duplication
        dup1 = self.db.save_ai_insight(original)
        self.assertEqual(dup1.insight_id, original.insight_id)

        # Inserting a new insight_id for the SAME action_id must also deduplicate
        dup2 = self.db.save_ai_insight(
            AIInsight(
                insight_id="ai-duplicate-attempt",
                machine_id="CNC-MILL-01",
                action_id=res.decision.action_id,
                source="nvidia_nemotron",
                status=AIInsightStatus.SUCCESS,
                available=True,
                failure_explanation="Should not overwrite original",
            )
        )
        self.assertEqual(dup2.insight_id, original.insight_id)
        self.assertEqual(len(self.db.get_ai_insights(action_id=res.decision.action_id)), 1)

    def test_secret_redaction_before_database_persistence(self) -> None:
        secret = "nvapi-SUPER_SECRET_SHOULD_NEVER_PERSIST_999"
        stored = self.db.save_ai_insight(
            AIInsight(
                machine_id="CNC-MILL-01",
                source="rule_based_fallback",
                status=AIInsightStatus.AUTH_ERROR,
                available=False,
                failure_explanation=f"Leak attempt {secret}",
                likely_causes=[f"Cause with {secret}"],
                preventive_recommendations=["Action with Bearer abc.def.ghi"],
                confidence_note=f"Note {secret}",
                error_summary=f"Auth failed with {secret}",
            )
        )
        fetched = self.db.get_ai_insight(stored.insight_id)
        dump = json.dumps(fetched.model_dump(mode="json"))
        self.assertNotIn(secret, dump)
        self.assertNotIn("abc.def.ghi", dump)
        self.assertIn("[REDACTED_NVIDIA_KEY]", dump)


class TestAIInsightsAPIAndSafety(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._tmpdir = tempfile.TemporaryDirectory()
        cls.db_path = Path(cls._tmpdir.name) / "api_ai.db"
        cls.port = _find_free_port()
        cls.base_url = f"http://127.0.0.1:{cls.port}"

        app = create_app(
            db_path=cls.db_path,
            nvidia_service=_make_mock_nvidia_service(),
        )
        config = uvicorn.Config(app, host="127.0.0.1", port=cls.port, log_level="warning")
        cls.server = uvicorn.Server(config)
        cls.thread = threading.Thread(target=cls.server.run, daemon=True)
        cls.thread.start()

        deadline = time.time() + 5.0
        while time.time() < deadline:
            try:
                if requests.get(f"{cls.base_url}/health", timeout=0.5).status_code == 200:
                    break
            except requests.RequestException:
                time.sleep(0.05)
        else:
            raise RuntimeError("API test server failed to start.")

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.should_exit = True
        cls.thread.join(timeout=5.0)
        cls._tmpdir.cleanup()

    def test_empty_history_unknown_id_and_invalid_filters(self) -> None:
        empty = requests.get(f"{self.base_url}/ai-insights", timeout=5)
        self.assertEqual(empty.status_code, 200)
        self.assertEqual(empty.json()["count"], 0)
        self.assertEqual(empty.json()["insights"], [])

        missing = requests.get(f"{self.base_url}/ai-insights/ai-doesnotexist", timeout=5)
        self.assertEqual(missing.status_code, 404)

        bad_status = requests.get(
            f"{self.base_url}/ai-insights",
            params={"status": "not_a_real_status"},
            timeout=5,
        )
        self.assertEqual(bad_status.status_code, 422)

        bad_limit = requests.get(
            f"{self.base_url}/ai-insights",
            params={"limit": 0},
            timeout=5,
        )
        self.assertEqual(bad_limit.status_code, 422)

    def test_full_pipeline_persists_ai_insight_without_affecting_safety(self) -> None:
        run_resp = requests.post(
            f"{self.base_url}/agents/run",
            json={"machine_id": "CNC-AI-01", "scenario": "critical", "seed": 42},
            timeout=5,
        )
        self.assertEqual(run_resp.status_code, 200)
        data = run_resp.json()

        # Safety invariants strictly preserved
        self.assertEqual(data["decision"]["decision_type"], DecisionType.EMERGENCY_SHUTDOWN.value)
        self.assertTrue(data["decision"]["requires_approval"])
        self.assertEqual(data["execution"]["status"], ActionStatus.PENDING_APPROVAL.value)
        self.assertFalse(data["execution"]["executed"])

        insight_id = data["ai_insight"]["insight_id"]
        reading_id = data["reading"]["reading_id"]
        self.assertEqual(data["ai_insight"]["status"], "success")
        self.assertEqual(data["ai_insight"]["reading_id"], reading_id)

        # Retrieve via API client
        client = FactoryAPIClient(base_url=self.base_url)
        list_res = client.get_ai_insights(machine_id="CNC-AI-01", status="success", reading_id=reading_id)
        self.assertTrue(list_res.ok)
        self.assertEqual(list_res.data["count"], 1)

        detail_res = client.get_ai_insight(insight_id)
        self.assertTrue(detail_res.ok)
        self.assertEqual(detail_res.data["insight_id"], insight_id)
        self.assertNotIn("nvapi-", json.dumps(detail_res.data))

        # Normal reading with include_ai_insights=false stores disabled metadata
        skip_resp = requests.post(
            f"{self.base_url}/agents/run",
            json={"machine_id": "CNC-AI-01", "scenario": "normal", "include_ai_insights": False},
            timeout=5,
        )
        self.assertEqual(skip_resp.status_code, 200)
        self.assertEqual(skip_resp.json()["ai_insight"]["status"], "disabled")

    def test_nvidia_failure_does_not_interrupt_orchestration(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db = Database(db_path=Path(tmpdir) / "fail_orch.db")
            req = httpx2.Request("POST", "https://integrate.api.nvidia.com/v1/chat/completions")
            failing_svc = _make_mock_nvidia_service(side_effect=APITimeoutError(request=req))
            orch = OrchestrationAgent(db=db, nvidia_service=failing_svc)
            sim = MachineSimulator()

            res = orch.run_pipeline(sim.generate_reading(ScenarioType.CRITICAL, seed=7))
            self.assertEqual(res.decision.decision_type, DecisionType.EMERGENCY_SHUTDOWN)
            self.assertEqual(res.execution.status, ActionStatus.PENDING_APPROVAL)
            self.assertFalse(res.execution.executed)
            self.assertEqual(res.ai_insight.status, AIInsightStatus.TIMEOUT)
            self.assertEqual(len(db.get_ai_insights(status="timeout")), 1)


class TestDashboardAIIntegration(unittest.TestCase):
    def test_ai_metrics_empty_and_populated_readonly_no_mutation(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "dash_ai.db"
            db = Database(db_path=db_path)

            # Empty metrics
            snap_empty = filter_valid_snapshot(FactoryDataLoader(db_path=db_path).load_snapshot())
            empty_metrics = compute_ai_insight_metrics(snap_empty.ai_insights)
            self.assertEqual(empty_metrics["total_requests"], 0)
            self.assertEqual(empty_metrics["successful_count"], 0)
            self.assertEqual(empty_metrics["failed_count"], 0)
            self.assertIsNone(empty_metrics["avg_latency_ms"])

            # Add one success, one invalid machine_id success (must be excluded!), one timeout
            db.save_ai_insight(
                AIInsight(
                    machine_id="CNC-MILL-01",
                    source="nvidia_nemotron",
                    status=AIInsightStatus.SUCCESS,
                    available=True,
                    latency_ms=1500.0,
                    token_usage={"prompt_tokens": 100, "completion_tokens": 200, "total_tokens": 300},
                )
            )
            db.save_ai_insight(
                AIInsight(
                    machine_id="critical",  # invalid machine ID
                    source="nvidia_nemotron",
                    status=AIInsightStatus.SUCCESS,
                    available=True,
                    latency_ms=9999.0,
                    token_usage={"prompt_tokens": 500, "completion_tokens": 500, "total_tokens": 1000},
                )
            )
            db.save_ai_insight(
                AIInsight(
                    machine_id="CNC-MILL-01",
                    source="rule_based_fallback",
                    status=AIInsightStatus.TIMEOUT,
                    available=False,
                    latency_ms=5000.0,
                )
            )

            mtime_before = db_path.stat().st_mtime_ns
            snap = filter_valid_snapshot(FactoryDataLoader(db_path=db_path).load_snapshot())
            mtime_after = db_path.stat().st_mtime_ns

            # Read-only loader never modifies DB file
            self.assertEqual(mtime_before, mtime_after)
            self.assertEqual(len(snap.ai_insights), 2)
            self.assertIn("critical", snap.excluded_machine_ids)

            metrics = compute_ai_insight_metrics(snap.ai_insights)
            self.assertEqual(metrics["total_requests"], 2)
            self.assertEqual(metrics["successful_count"], 1)
            self.assertEqual(metrics["failed_count"], 1)
            self.assertEqual(metrics["avg_latency_ms"], 3250.0)
            self.assertEqual(metrics["total_tokens"], 300)

    def test_streamlit_pages_render_with_empty_ai_history_and_backend_offline(self) -> None:
        from streamlit.testing.v1 import AppTest

        dashboard_path = str(Path(__file__).resolve().parent.parent / "frontend" / "dashboard.py")
        at = AppTest.from_file(dashboard_path, default_timeout=20)
        at.session_state["api_base_url"] = "http://127.0.0.1:1"  # unreachable backend
        at.run()
        self.assertFalse(at.exception)

        for target in ("Predictive Maintenance", "Agent Intelligence", "Human Approval", "System Settings"):
            opt = next(o for o in at.sidebar.radio[0].options if target in o)
            at.sidebar.radio[0].set_value(opt).run()
            self.assertFalse(at.exception, f"Exception rendering {target}: {at.exception}")
            if target == "System Settings":
                self.assertIn("OFFLINE", " ".join(m.value for m in at.markdown))
                self.assertTrue(len(at.warning) >= 1)
            elif target == "Human Approval":
                self.assertTrue(len(at.error) >= 1)
            else:
                # No global top FastAPI offline warning on non-settings pages; sidebar shows Offline accurately
                self.assertIn("Offline", " ".join(m.value for m in at.sidebar.markdown))

    def test_streamlit_pages_render_with_populated_ai_history_and_filters(self) -> None:
        from unittest.mock import patch
        from streamlit.testing.v1 import AppTest

        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "pop_dash.db"
            db = Database(db_path=db_path)
            sim = MachineSimulator()
            orch_ok = OrchestrationAgent(db=db, nvidia_service=_make_mock_nvidia_service())
            orch_ok.run_pipeline(sim.generate_reading(ScenarioType.CRITICAL, machine_id="CNC-MILL-01", seed=1))
            req = httpx2.Request("POST", "https://integrate.api.nvidia.com/v1/chat/completions")
            orch_fail = OrchestrationAgent(
                db=db,
                nvidia_service=_make_mock_nvidia_service(side_effect=APITimeoutError(request=req)),
            )
            orch_fail.run_pipeline(sim.generate_reading(ScenarioType.WARNING, machine_id="CNC-MILL-02", seed=2))

            dashboard_path = str(Path(__file__).resolve().parent.parent / "frontend" / "dashboard.py")
            with patch("backend.config.DEFAULT_DB_PATH", db_path):
                at = AppTest.from_file(dashboard_path, default_timeout=20)
                at.session_state["api_base_url"] = "http://127.0.0.1:1"
                at.run()
                self.assertFalse(at.exception)

                # Predictive Maintenance displays NVIDIA advisory section & exact label
                pred_opt = next(o for o in at.sidebar.radio[0].options if "Predictive Maintenance" in o)
                at.sidebar.radio[0].set_value(pred_opt).run()
                self.assertFalse(at.exception)
                all_md = " ".join(m.value for m in at.markdown)
                self.assertIn("NVIDIA Nemotron – AI Maintenance Advisory", all_md)
                self.assertIn("Rule-Based Official Assessment", all_md)

                # Agent Intelligence displays metrics & interactive filters
                ag_opt = next(o for o in at.sidebar.radio[0].options if "Agent Intelligence" in o)
                at.sidebar.radio[0].set_value(ag_opt).run()
                self.assertFalse(at.exception)
                status_box = next(s for s in at.selectbox if s.key == "ai_hist_status")
                status_box.set_value("success").run()
                self.assertFalse(at.exception)

                # Human Approval separates rule-based, AI advisory, and human approval status
                ha_opt = next(o for o in at.sidebar.radio[0].options if "Human Approval" in o)
                at.sidebar.radio[0].set_value(ha_opt).run()
                self.assertFalse(at.exception)
                ha_md = " ".join(m.value for m in at.markdown)
                self.assertIn("Rule-Based Official Assessment", ha_md)
                self.assertIn("Human Approval Status", ha_md)
                self.assertTrue(any("AI Advisory – NVIDIA Nemotron" in e.label for e in at.expander))


if __name__ == "__main__":
    unittest.main()
