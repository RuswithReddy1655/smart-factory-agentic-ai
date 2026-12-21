"""Strict isolation and UI verification tests for Public Demo Mode."""

from __future__ import annotations

import os
import unittest
from pathlib import Path
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

from frontend.utils.demo_data import (
    DemoAPIClient,
    build_demo_snapshot,
    is_demo_mode,
)

DASHBOARD_PATH = str(Path(__file__).resolve().parent.parent / "frontend" / "dashboard.py")


class TestPublicDemoModeIsolation(unittest.TestCase):
    def test_demo_snapshot_contains_required_machines_and_no_resume_urls(self) -> None:
        snap = build_demo_snapshot()
        self.assertTrue(snap.connected)
        self.assertEqual(len(snap.tables_found), 8)

        machines = set(snap.sensor_readings["machine_id"].unique().tolist())
        self.assertIn("CNC-MILL-01", machines)
        self.assertIn("CNC-LATHE-02", machines)
        self.assertIn("HYDRAULIC-PRESS-03", machines)

        scenarios = set(snap.sensor_readings["scenario"].unique().tolist())
        self.assertEqual(scenarios, {"normal", "warning", "critical"})

        statuses = set(snap.executions["status"].unique().tolist())
        self.assertTrue({"pending_approval", "approved_and_executed", "rejected", "executed"}.issubset(statuses))

        # No secret resume URL column anywhere in synthetic data
        self.assertNotIn("resume_url", snap.workflow_approvals.columns)
        self.assertNotIn("nvapi-", snap.ai_insights.to_json(date_format="iso"))
        self.assertNotIn("webhook", snap.audit_logs.to_json(date_format="iso").lower())

    def test_demo_api_client_never_makes_network_calls(self) -> None:
        client = DemoAPIClient()
        with patch("requests.request", side_effect=AssertionError("HTTP forbidden in demo mode")):
            self.assertFalse(client.health().ok)
            self.assertFalse(client.get_sensor_data().ok)
            self.assertFalse(client.simulate_machine("CNC-MILL-01", "critical").ok)
            self.assertFalse(client.run_agents(machine_id="CNC-MILL-01", scenario="critical").ok)
            self.assertFalse(client.approve_action("demo-act-pending-01").ok)
            self.assertFalse(client.reject_action("demo-act-pending-01").ok)
            self.assertFalse(client.get_ai_insights().ok)
            self.assertFalse(client.get_ai_insight("demo-ai-01").ok)
            self.assertFalse(client.trigger_workflow(machine_id="CNC-MILL-01", scenario="critical").ok)
            wf = client.get_workflow_status()
            self.assertFalse(wf.ok)
            self.assertFalse(wf.data["n8n_reachable"])
            self.assertFalse(wf.data["webhook_configured"])

    def test_all_eight_pages_render_without_db_http_or_env_and_disable_real_actions(self) -> None:
        env_patch = {"DEMO_MODE": "true"}
        with (
            patch.dict(os.environ, env_patch, clear=False),
            patch("sqlite3.connect", side_effect=AssertionError("SQLite forbidden in demo mode")),
            patch("requests.request", side_effect=AssertionError("HTTP forbidden in demo mode")),
            patch("backend.config.DEFAULT_DB_PATH", Path("/nonexistent/should_never_open.db")),
        ):
            self.assertTrue(is_demo_mode())
            at = AppTest.from_file(DASHBOARD_PATH, default_timeout=25)
            at.run()
            self.assertFalse(at.exception)

            # Sidebar shows Operations Platform & clean system status labels, zero Public Demo branding, zero localhost URLs
            sidebar_md = " ".join(m.value for m in at.sidebar.markdown)
            self.assertNotIn("PUBLIC DEMO MODE", sidebar_md)
            self.assertNotIn("Public Demo", sidebar_md)
            self.assertNotIn("Synthetic Sandbox", sidebar_md)
            self.assertIn("Operations Platform", sidebar_md)
            self.assertIn("Sample Dataset", sidebar_md)
            self.assertIn("Local Integration Disabled", sidebar_md)
            self.assertIn("Not Connected", sidebar_md)
            self.assertIn("Simulation Only", sidebar_md)
            self.assertNotIn("127.0.0.1:8000", sidebar_md)
            self.assertNotIn("localhost", sidebar_md.lower())

            # No top PUBLIC DEMO MODE banner
            top_info = " ".join(i.value for i in at.info)
            self.assertNotIn("PUBLIC DEMO MODE", top_info)
            self.assertNotIn("Public Demo", top_info)

            options = list(at.sidebar.radio[0].options)
            self.assertEqual(len(options), 8)

            for opt in options:
                at.sidebar.radio[0].set_value(opt).run()
                self.assertFalse(at.exception, f"Demo mode exception on {opt}: {at.exception}")
                all_md = " ".join(m.value for m in at.markdown)
                all_err = " ".join(e.value for e in at.error)
                all_warn = " ".join(w.value for w in at.warning)
                # Verify no Public Demo branding or misleading offline banners
                self.assertNotIn(">DEMO MODE<", all_md, f"Duplicate DEMO MODE badge on {opt}")
                self.assertNotIn("Public Demo", all_md, f"Public Demo text found on {opt}")
                self.assertNotIn("FastAPI backend is offline", all_err, f"Misleading offline error on {opt}")
                self.assertNotIn("FastAPI backend is offline", all_warn, f"Misleading offline warning on {opt}")
                self.assertNotIn("127.0.0.1:8000", all_md, f"Localhost URL leaked on {opt}")
                self.assertNotIn("127.0.0.1:8000", all_err, f"Localhost URL leaked in error on {opt}")
                self.assertNotIn("n8n Unreachable", all_md, f"Misleading n8n Unreachable badge on {opt}")

                if "Overview" in opt:
                    btn = next(b for b in at.button if b.key == "overview_sim_run_btn")
                    self.assertTrue(btn.disabled)
                elif "Machine Monitoring" in opt:
                    btn = next(b for b in at.button if b.key == "mon_sim_run_btn")
                    self.assertTrue(btn.disabled)
                elif "Agent Intelligence" in opt:
                    self.assertTrue(next(b for b in at.button if b.key == "agents_sim_run_btn").disabled)
                    self.assertTrue(next(b for b in at.button if b.key == "agents_n8n_trigger_btn").disabled)
                    self.assertIn("n8n: Local Integration Disabled", all_md)
                    self.assertIn("NOT CONNECTED", all_md)
                elif "Human Approval" in opt:
                    # No real n8n waiting messages or reviewer credentials in isolated mode
                    self.assertNotIn("Waiting for n8n registration", all_md)
                    self.assertNotIn("Default Reviewer Credentials", all_md)
                    self.assertIn("Approval: Pending", all_md)
                    self.assertIn("Workflow: Simulated", all_md)
                    self.assertIn("Integration: Local Disabled", all_md)
                    self.assertIn("Execution: Simulated", all_md)

                    # Real Approve/Reject buttons MUST be disabled in demo mode
                    real_app = next(b for b in at.button if b.key == "btn_approve_demo-act-pending-01")
                    real_rej = next(b for b in at.button if b.key == "btn_reject_demo-act-pending-01")
                    self.assertTrue(real_app.disabled)
                    self.assertTrue(real_rej.disabled)

                    # Session-only preview button updates temporary session state ONLY
                    preview_btn = next(b for b in at.button if b.key == "btn_demo_approve_demo-act-pending-01")
                    self.assertEqual(preview_btn.label, "Preview Approval (Session Only)")
                    self.assertFalse(preview_btn.disabled)
                    preview_btn.click().run()
                    self.assertFalse(at.exception)
                    demo_snap = at.session_state["demo_snapshot"]
                    row = demo_snap.executions[demo_snap.executions["action_id"] == "demo-act-pending-01"].iloc[0]
                    self.assertEqual(row["status"], "approved_and_executed")
                    self.assertIn("SESSION PREVIEW", str(row["review_note"]))

                    # Reset restores initial demo queue cleanly
                    next(b for b in at.button if b.key == "btn_reset_demo_queue").click().run()
                    self.assertFalse(at.exception)
                    demo_snap2 = at.session_state["demo_snapshot"]
                    row2 = demo_snap2.executions[demo_snap2.executions["action_id"] == "demo-act-pending-01"].iloc[0]
                    self.assertEqual(row2["status"], "pending_approval")
                elif "Digital Twin" in opt:
                    self.assertTrue(next(b for b in at.button if b.key == "twin_sim_run_btn").disabled)
                elif "System Settings" in opt:
                    self.assertTrue(next(b for b in at.button if b.key == "settings_apply_url").disabled)
                    self.assertTrue(next(b for b in at.button if b.key == "settings_reset_url").disabled)
                    self.assertIn("NOT CONNECTED", all_md)
                    self.assertIn("Sample factory data is used in this environment. Live integrations and machine execution are not connected.", all_md)
                    self.assertIn("Sample Dataset", all_md)
                    self.assertIn("Local Integration Disabled", all_md)
                    self.assertNotIn("smart_factory.db", all_md)
                    for df_el in at.dataframe:
                        self.assertNotIn("127.0.0.1:8000", df_el.value.to_string())

    def test_private_local_mode_remains_default_when_demo_flag_unset(self) -> None:
        cleaned_env = {
            k: v for k, v in os.environ.items()
            if k not in {"DEMO_MODE", "SMART_FACTORY_DEMO_MODE", "STREAMLIT_SHARING_MODE", "STREAMLIT_CLOUD", "IS_STREAMLIT_CLOUD"}
        }
        with (
            patch.dict(os.environ, cleaned_env, clear=True),
            patch("frontend.utils.demo_data._STREAMLIT_CLOUD_MOUNT", Path("/nonexistent/local_only")),
        ):
            self.assertFalse(is_demo_mode())

    def test_auto_enables_demo_mode_on_streamlit_cloud_without_env_or_db(self) -> None:
        cleaned_env = {
            k: v for k, v in os.environ.items()
            if k not in {"DEMO_MODE", "SMART_FACTORY_DEMO_MODE", "STREAMLIT_SHARING_MODE", "STREAMLIT_CLOUD", "IS_STREAMLIT_CLOUD"}
        }
        with (
            patch.dict(os.environ, cleaned_env, clear=True),
            patch("frontend.utils.demo_data.is_streamlit_cloud", return_value=True),
            patch("sqlite3.connect", side_effect=AssertionError("SQLite forbidden on cloud demo")),
            patch("requests.request", side_effect=AssertionError("HTTP forbidden on cloud demo")),
            patch("backend.config.DEFAULT_DB_PATH", Path("/mount/src/smart-factory-agentic-ai/database/smart_factory.db")),
        ):
            self.assertTrue(is_demo_mode())
            at = AppTest.from_file(DASHBOARD_PATH, default_timeout=25)
            at.run()
            self.assertFalse(at.exception)
            sidebar_md = " ".join(m.value for m in at.sidebar.markdown)
            self.assertIn("Operations Platform", sidebar_md)
            self.assertIn("Sample Dataset", sidebar_md)
            self.assertNotIn("Public Demo", sidebar_md)
            self.assertNotIn("PUBLIC DEMO MODE", " ".join(i.value for i in at.info))
            for opt in at.sidebar.radio[0].options:
                at.sidebar.radio[0].set_value(opt).run()
                self.assertFalse(at.exception, f"Cloud auto-demo failed on {opt}: {at.exception}")
                self.assertNotIn("Database file not found", " ".join(e.value for e in at.error))

    def test_explicit_demo_mode_false_overrides_cloud_default(self) -> None:
        with (
            patch.dict(os.environ, {"DEMO_MODE": "false"}, clear=False),
            patch("frontend.utils.demo_data.is_streamlit_cloud", return_value=True),
        ):
            self.assertFalse(is_demo_mode())

    def test_streamlit_sharing_env_marker_auto_enables_demo_mode(self) -> None:
        cleaned_env = {
            k: v for k, v in os.environ.items()
            if k not in {"DEMO_MODE", "SMART_FACTORY_DEMO_MODE", "STREAMLIT_CLOUD", "IS_STREAMLIT_CLOUD"}
        }
        cleaned_env["STREAMLIT_SHARING_MODE"] = "streamlit_sharing"
        with (
            patch.dict(os.environ, cleaned_env, clear=True),
            patch("frontend.utils.demo_data._STREAMLIT_CLOUD_MOUNT", Path("/nonexistent/local_only")),
        ):
            self.assertTrue(is_demo_mode())

    def test_local_mode_status_matrix_and_health_caching(self) -> None:
        import tempfile
        from unittest.mock import MagicMock

        from backend.database import Database
        from frontend.utils.api_client import APIResult

        with tempfile.TemporaryDirectory() as tmpdir:
            real_db = Path(tmpdir) / "local_ok.db"
            Database(db_path=real_db)
            missing_db = Path(tmpdir) / "does_not_exist.db"

            # Scenario 3 & 5: Local mode with FastAPI ONLINE + SQLite CONNECTED
            online_client = MagicMock()
            online_client.health.return_value = APIResult(
                ok=True, status_code=200, data={"status": "ok", "version": "0.1.0", "service": "Smart Factory API"}
            )
            online_client.get_workflow_status.return_value = APIResult(
                ok=True, status_code=200, data={"n8n_reachable": True, "webhook_configured": True, "pending_waits": 0}
            )
            with (
                patch.dict(os.environ, {"DEMO_MODE": "false"}, clear=False),
                patch("frontend.utils.demo_data._STREAMLIT_CLOUD_MOUNT", Path("/nonexistent/local_only")),
                patch("backend.config.DEFAULT_DB_PATH", real_db),
                patch("frontend.utils.api_client.FactoryAPIClient", return_value=online_client),
            ):
                at = AppTest.from_file(DASHBOARD_PATH, default_timeout=25)
                at.run()
                self.assertFalse(at.exception)
                sb = " ".join(m.value for m in at.sidebar.markdown)
                self.assertIn("Online", sb)
                self.assertIn("Connected", sb)
                self.assertEqual(online_client.health.call_count, 1)

                # Navigating within cache TTL does NOT spam /health
                settings_opt = next(o for o in at.sidebar.radio[0].options if "System Settings" in o)
                at.sidebar.radio[0].set_value(settings_opt).run()
                self.assertEqual(online_client.health.call_count, 1)
                self.assertIn("ONLINE", " ".join(m.value for m in at.markdown))
                self.assertIn("CONNECTED", " ".join(m.value for m in at.markdown))

                # Manual Refresh forces a fresh /health check
                next(b for b in at.sidebar.button if b.key == "sidebar_refresh_btn").click().run()
                self.assertEqual(online_client.health.call_count, 2)

            # Scenario 4 & 6: Local mode with FastAPI OFFLINE + SQLite MISSING
            offline_client = MagicMock()
            offline_client.health.return_value = APIResult(
                ok=False, status_code=None, error="Connection refused"
            )
            with (
                patch.dict(os.environ, {"DEMO_MODE": "false"}, clear=False),
                patch("frontend.utils.demo_data._STREAMLIT_CLOUD_MOUNT", Path("/nonexistent/local_only")),
                patch("backend.config.DEFAULT_DB_PATH", missing_db),
                patch("frontend.utils.api_client.FactoryAPIClient", return_value=offline_client),
            ):
                at2 = AppTest.from_file(DASHBOARD_PATH, default_timeout=25)
                at2.run()
                self.assertFalse(at2.exception)
                sb2 = " ".join(m.value for m in at2.sidebar.markdown)
                self.assertIn("Offline", sb2)
                # Global yellow FastAPI warning banner MUST NOT appear on Overview
                self.assertFalse(any("FastAPI backend at" in w.value for w in at2.warning))
                self.assertTrue(len(at2.error) >= 1)
                # System Settings displays local troubleshooting info when FastAPI is offline
                settings_opt2 = next(o for o in at2.sidebar.radio[0].options if "System Settings" in o)
                at2.sidebar.radio[0].set_value(settings_opt2).run()
                self.assertTrue(any("currently unreachable" in w.value for w in at2.warning))


if __name__ == "__main__":
    unittest.main()
