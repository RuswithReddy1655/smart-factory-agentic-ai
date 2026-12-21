"""Comprehensive tests for FastAPI <-> n8n workflow integration."""

from __future__ import annotations

import socket
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import requests
import uvicorn

from backend.agents.orchestration_agent import OrchestrationAgent
from backend.config import N8nConfig, NvidiaConfig
from backend.database import Database
from backend.main import create_app
from backend.models import ScenarioType, WorkflowExecutionStatus
from backend.services.n8n_service import (
    DuplicateWorkflowTriggerError,
    N8nWorkflowService,
    _sanitize_n8n_text,
)
from backend.services.nvidia_service import NvidiaMaintenanceService
from backend.simulator.machine_simulator import MachineSimulator
from frontend.utils.api_client import FactoryAPIClient


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _fake_response(status_code: int, json_data=None, text: str = "") -> SimpleNamespace:
    resp = SimpleNamespace(status_code=status_code, text=text)

    def _json():
        if json_data is None:
            raise ValueError("No JSON body")
        return json_data

    resp.json = _json
    return resp


def _sample_pipeline_json(
    scenario: str = "normal",
    exec_status: str = "executed",
    requires_approval: bool = False,
    action_id: str = "act-test123",
    ai_status: str = "skipped_normal",
    ai_available: bool = False,
) -> dict:
    return {
        "reading": {
            "reading_id": "rdg-test123",
            "machine_id": "CNC-MILL-01",
            "temperature": 66.5 if scenario == "normal" else 88.2 if scenario == "warning" else 108.4,
            "vibration": 1.6 if scenario == "normal" else 5.5 if scenario == "warning" else 9.1,
            "rpm": 1500.0 if scenario == "normal" else 1780.0 if scenario == "warning" else 1975.0,
        },
        "anomaly_report": {"status": scenario},
        "risk_assessment": {
            "risk_score": 10.5 if scenario == "normal" else 58.2 if scenario == "warning" else 94.1,
            "risk_level": "low" if scenario == "normal" else "medium" if scenario == "warning" else "critical",
        },
        "decision": {
            "action_id": action_id,
            "decision_type": "continue_monitoring"
            if scenario == "normal"
            else "throttle_and_inspect"
            if scenario == "warning"
            else "emergency_shutdown",
            "requires_approval": requires_approval,
        },
        "execution": {"status": exec_status},
        "ai_insight": {"status": ai_status, "available": ai_available},
    }


class TestN8nWorkflowService(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmpdir.name) / "n8n_test.db"
        self.db = Database(db_path=self.db_path)
        self.config = N8nConfig(
            webhook_url="http://127.0.0.1:5678/webhook/smart-factory-secret",
            health_url="http://127.0.0.1:5678/healthz",
            auth_token="super-secret-webhook-token",
            timeout_seconds=5.0,
            duplicate_cooldown_seconds=3.0,
        )

    def tearDown(self) -> None:
        self._tmpdir.cleanup()

    def test_config_and_sanitizer_never_expose_webhook_url_or_token(self) -> None:
        rendered = repr(self.config)
        self.assertNotIn("smart-factory-secret", rendered)
        self.assertNotIn("super-secret-webhook-token", rendered)
        self.assertIn("webhook_configured=True", rendered)

        cleaned = _sanitize_n8n_text(
            f"Error calling {self.config.webhook_url} with token {self.config.auth_token} Bearer abc.def",
            self.config,
        )
        self.assertNotIn("smart-factory-secret", cleaned)
        self.assertNotIn("super-secret-webhook-token", cleaned)
        self.assertNotIn("abc.def", cleaned)

    def test_status_available_unavailable_and_unconfigured(self) -> None:
        http_ok = MagicMock()
        http_ok.get.return_value = _fake_response(200, {"status": "ok"})
        svc_ok = N8nWorkflowService(config=self.config, db=self.db, http_session=http_ok)
        st_ok = svc_ok.get_status()
        self.assertEqual(st_ok.automation_status, "ready")
        self.assertTrue(st_ok.n8n_reachable)
        self.assertTrue(st_ok.webhook_configured)
        self.assertEqual(st_ok.workflow_active, "reachable_unverified")
        self.assertIsNone(st_ok.health_detail)
        # Webhook URL must never appear in status payload
        self.assertNotIn("smart-factory-secret", st_ok.model_dump_json())

        # Webhook configured + n8n offline -> unreachable with secret-free diagnostic
        http_down = MagicMock()
        http_down.get.side_effect = requests.exceptions.ConnectionError(
            f"refused connecting to {self.config.webhook_url} token={self.config.auth_token}"
        )
        svc_down = N8nWorkflowService(config=self.config, db=self.db, http_session=http_down)
        st_down = svc_down.get_status()
        self.assertEqual(st_down.automation_status, "n8n_offline")
        self.assertFalse(st_down.n8n_reachable)
        self.assertTrue(st_down.webhook_configured)
        self.assertEqual(st_down.workflow_active, "unverified")
        self.assertIn("connection refused", (st_down.health_detail or "").lower())
        self.assertNotIn("smart-factory-secret", st_down.health_detail or "")
        self.assertNotIn("super-secret-webhook-token", st_down.health_detail or "")

        # Timeout & HTTP 503 diagnostics
        http_to = MagicMock()
        http_to.get.side_effect = requests.exceptions.ReadTimeout("timed out")
        st_to = N8nWorkflowService(config=self.config, db=self.db, http_session=http_to).get_status()
        self.assertFalse(st_to.n8n_reachable)
        self.assertIn("timed out", (st_to.health_detail or "").lower())

        http_503 = MagicMock()
        http_503.get.return_value = _fake_response(503, None, "unavailable")
        st_503 = N8nWorkflowService(config=self.config, db=self.db, http_session=http_503).get_status()
        self.assertFalse(st_503.n8n_reachable)
        self.assertIn("503", st_503.health_detail or "")

        # 404 webhook marks workflow_active='inactive' even when /healthz is 200
        http_404 = MagicMock()
        http_404.get.return_value = _fake_response(200, {"status": "ok"})
        http_404.post.return_value = _fake_response(404, None, "not registered")
        svc_404 = N8nWorkflowService(config=self.config, db=self.db, http_session=http_404)
        svc_404.trigger_workflow(machine_id="CNC-MILL-01", scenario=ScenarioType.NORMAL)
        st_404 = svc_404.get_status()
        self.assertTrue(st_404.n8n_reachable)
        self.assertEqual(st_404.workflow_active, "inactive")

        unconf = N8nWorkflowService(config=N8nConfig(webhook_url=""), db=self.db, http_session=http_ok)
        st_unconf = unconf.get_status()
        self.assertEqual(st_unconf.automation_status, "not_configured")
        self.assertEqual(st_unconf.workflow_active, "not_configured")
        self.assertFalse(st_unconf.webhook_configured)

    def test_normal_warning_and_critical_scenarios(self) -> None:
        http = MagicMock()
        svc = N8nWorkflowService(
            config=N8nConfig(
                webhook_url=self.config.webhook_url,
                duplicate_cooldown_seconds=0.0,
            ),
            db=self.db,
            http_session=http,
        )

        # Normal -> completed
        http.post.return_value = _fake_response(200, _sample_pipeline_json("normal", "executed", False))
        r_norm = svc.trigger_workflow(machine_id="CNC-MILL-01", scenario=ScenarioType.NORMAL)
        self.assertEqual(r_norm.workflow_status, WorkflowExecutionStatus.COMPLETED)
        self.assertEqual(r_norm.temperature, 66.5)
        self.assertFalse(r_norm.requires_approval)
        self.assertIsNotNone(r_norm.completed_at)

        # Warning -> completed with AI advisory status
        http.post.return_value = _fake_response(
            200, _sample_pipeline_json("warning", "executed", False, ai_status="success", ai_available=True)
        )
        r_warn = svc.trigger_workflow(machine_id="CNC-MILL-01", scenario=ScenarioType.WARNING)
        self.assertEqual(r_warn.workflow_status, WorkflowExecutionStatus.COMPLETED)
        self.assertEqual(r_warn.ai_status, "success")
        self.assertTrue(r_warn.ai_available)

        # Critical -> pending_approval (asynchronous, NOT marked completed!)
        http.post.return_value = _fake_response(
            200, _sample_pipeline_json("critical", "pending_approval", True, ai_status="success", ai_available=True)
        )
        r_crit = svc.trigger_workflow(machine_id="CNC-MILL-01", scenario=ScenarioType.CRITICAL)
        self.assertEqual(r_crit.workflow_status, WorkflowExecutionStatus.PENDING_APPROVAL)
        self.assertTrue(r_crit.asynchronous)
        self.assertTrue(r_crit.requires_approval)
        self.assertIsNone(r_crit.completed_at)

    def test_timeout_connection_error_404_500_and_async_ack(self) -> None:
        http = MagicMock()
        svc = N8nWorkflowService(
            config=N8nConfig(
                webhook_url=self.config.webhook_url,
                duplicate_cooldown_seconds=0.0,
            ),
            db=self.db,
            http_session=http,
        )

        # Wait-node timeout returns asynchronous submitted (does NOT fail/hang)
        http.post.side_effect = requests.exceptions.ReadTimeout("timed out")
        r_to = svc.trigger_workflow(machine_id="CNC-MILL-01", scenario=ScenarioType.CRITICAL)
        self.assertEqual(r_to.workflow_status, WorkflowExecutionStatus.SUBMITTED)
        self.assertTrue(r_to.asynchronous)

        # Connection error -> failed with redacted URL
        http.post.side_effect = requests.exceptions.ConnectionError(
            f"Failed to connect to {self.config.webhook_url}"
        )
        r_conn = svc.trigger_workflow(machine_id="CNC-MILL-01", scenario=ScenarioType.NORMAL)
        self.assertEqual(r_conn.workflow_status, WorkflowExecutionStatus.FAILED)
        self.assertNotIn("smart-factory-secret", r_conn.error_summary or "")

        # Inactive workflow 404 -> failed with helpful hint
        http.post.side_effect = None
        http.post.return_value = _fake_response(404, {"message": "not registered"}, "not registered")
        r_404 = svc.trigger_workflow(machine_id="CNC-MILL-01", scenario=ScenarioType.WARNING)
        self.assertEqual(r_404.workflow_status, WorkflowExecutionStatus.FAILED)
        self.assertIn("Active", r_404.message)

        # Workflow 500 -> failed
        http.post.return_value = _fake_response(500, None, "internal failure")
        r_500 = svc.trigger_workflow(machine_id="CNC-MILL-01", scenario=ScenarioType.WARNING)
        self.assertEqual(r_500.workflow_status, WorkflowExecutionStatus.FAILED)

        # Async n8n immediate acknowledgment
        http.post.return_value = _fake_response(200, {"message": "Workflow was started"})
        r_ack = svc.trigger_workflow(machine_id="CNC-MILL-01", scenario=ScenarioType.CRITICAL)
        self.assertEqual(r_ack.workflow_status, WorkflowExecutionStatus.SUBMITTED)
        self.assertTrue(r_ack.asynchronous)

    def test_duplicate_submission_blocked_within_cooldown(self) -> None:
        http = MagicMock()
        http.post.return_value = _fake_response(200, _sample_pipeline_json("normal", "executed", False))
        svc = N8nWorkflowService(config=self.config, db=self.db, http_session=http)

        svc.trigger_workflow(machine_id="CNC-MILL-01", scenario=ScenarioType.NORMAL)
        with self.assertRaises(DuplicateWorkflowTriggerError):
            svc.trigger_workflow(machine_id="CNC-MILL-01", scenario=ScenarioType.NORMAL)

    def test_status_syncs_after_human_approval_and_rejection_in_sqlite(self) -> None:
        orch = OrchestrationAgent(db=self.db)
        sim = MachineSimulator()
        crit1 = orch.run_pipeline(sim.generate_reading(ScenarioType.CRITICAL, machine_id="CNC-01", seed=1))
        crit2 = orch.run_pipeline(sim.generate_reading(ScenarioType.CRITICAL, machine_id="CNC-02", seed=2))

        http = MagicMock()
        http.get.return_value = _fake_response(200, {"status": "ok"})
        svc = N8nWorkflowService(
            config=N8nConfig(webhook_url=self.config.webhook_url, duplicate_cooldown_seconds=0.0),
            db=self.db,
            http_session=http,
        )

        http.post.return_value = _fake_response(
            200,
            _sample_pipeline_json("critical", "pending_approval", True, action_id=crit1.decision.action_id),
        )
        svc.trigger_workflow(machine_id="CNC-01", scenario=ScenarioType.CRITICAL)

        http.post.return_value = _fake_response(
            200,
            _sample_pipeline_json("critical", "pending_approval", True, action_id=crit2.decision.action_id),
        )
        svc.trigger_workflow(machine_id="CNC-02", scenario=ScenarioType.CRITICAL)

        # Approve first, reject second via OrchestrationAgent
        orch.approve_action(crit1.decision.action_id, reviewer="operator")
        orch.reject_action(crit2.decision.action_id, reviewer="operator")

        status = svc.get_status()
        by_action = {t.action_id: t.workflow_status for t in status.recent_triggers}
        self.assertEqual(by_action[crit1.decision.action_id], WorkflowExecutionStatus.COMPLETED)
        self.assertEqual(by_action[crit2.decision.action_id], WorkflowExecutionStatus.REJECTED)


class TestN8nWorkflowAPIAndDashboard(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._tmpdir = tempfile.TemporaryDirectory()
        cls.db_path = Path(cls._tmpdir.name) / "n8n_api.db"
        cls.port = _find_free_port()
        cls.base_url = f"http://127.0.0.1:{cls.port}"

        http = MagicMock()
        http.get.return_value = _fake_response(200, {"status": "ok"})
        http.post.return_value = _fake_response(
            200,
            _sample_pipeline_json("warning", "executed", False, ai_status="success", ai_available=True),
        )
        n8n_svc = N8nWorkflowService(
            config=N8nConfig(
                webhook_url="http://127.0.0.1:5678/webhook/smart-factory-test",
                duplicate_cooldown_seconds=5.0,
            ),
            http_session=http,
        )
        app = create_app(
            db_path=cls.db_path,
            nvidia_service=NvidiaMaintenanceService(config=NvidiaConfig(api_key="", enabled=False)),
            n8n_service=n8n_svc,
        )
        config = uvicorn.Config(app, host="127.0.0.1", port=cls.port, log_level="warning")
        cls.server = uvicorn.Server(config)
        cls.thread = threading.Thread(target=cls.server.run, daemon=True)
        cls.thread.start()
        for _ in range(50):
            try:
                if requests.get(f"{cls.base_url}/health", timeout=0.5).status_code == 200:
                    break
            except requests.RequestException:
                time.sleep(0.05)

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.should_exit = True
        cls.thread.join(timeout=5.0)
        cls._tmpdir.cleanup()

    def test_workflow_endpoints_validation_duplicate_and_client(self) -> None:
        client = FactoryAPIClient(base_url=self.base_url)

        st = client.get_workflow_status()
        self.assertTrue(st.ok)
        self.assertEqual(st.data["automation_status"], "ready")
        self.assertTrue(st.data["n8n_reachable"])
        self.assertNotIn("smart-factory-test", str(st.data))

        # Invalid scenario & invalid machine_id return 422
        bad_scen = requests.post(
            f"{self.base_url}/workflow/trigger",
            json={"machine_id": "CNC-MILL-01", "scenario": "meltdown"},
            timeout=5,
        )
        self.assertEqual(bad_scen.status_code, 422)

        bad_mid = requests.post(
            f"{self.base_url}/workflow/trigger",
            json={"machine_id": "critical", "scenario": "normal"},
            timeout=5,
        )
        self.assertEqual(bad_mid.status_code, 422)

        # Valid trigger succeeds
        trig = client.trigger_workflow(machine_id="CNC-MILL-01", scenario="warning")
        self.assertTrue(trig.ok)
        self.assertEqual(trig.data["workflow_status"], "completed")
        self.assertEqual(trig.data["ai_status"], "success")

        # Immediate duplicate returns 409
        dup = client.trigger_workflow(machine_id="CNC-MILL-01", scenario="warning")
        self.assertFalse(dup.ok)
        self.assertEqual(dup.status_code, 409)

    def test_dashboard_agent_intelligence_renders_n8n_panel(self) -> None:
        from streamlit.testing.v1 import AppTest

        dashboard_path = str(Path(__file__).resolve().parent.parent / "frontend" / "dashboard.py")
        at = AppTest.from_file(dashboard_path, default_timeout=20)
        at.session_state["api_base_url"] = self.base_url
        at.run()
        self.assertFalse(at.exception)

        ag_opt = next(o for o in at.sidebar.radio[0].options if "Agent Intelligence" in o)
        at.sidebar.radio[0].set_value(ag_opt).run()
        self.assertFalse(at.exception)
        all_md = " ".join(m.value for m in at.markdown)
        self.assertIn("n8n Workflow Automation", all_md)
        self.assertIn("n8n: Connected", all_md)
        self.assertNotIn("smart-factory-test", all_md)


if __name__ == "__main__":
    unittest.main()
