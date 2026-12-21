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

            # Sidebar shows clear DEMO MODE badge & zero localhost URLs
            sidebar_md = " ".join(m.value for m in at.sidebar.markdown)
            self.assertIn("DEMO MODE", sidebar_md)
            self.assertIn("Demo Mode Active", sidebar_md)
            self.assertIn("Disabled in Public Demo", sidebar_md)
            self.assertIn("Synthetic Demo Data", sidebar_md)
            self.assertNotIn("127.0.0.1:8000", sidebar_md)
            self.assertNotIn("localhost", sidebar_md.lower())

            options = list(at.sidebar.radio[0].options)
            self.assertEqual(len(options), 8)

            for opt in options:
                at.sidebar.radio[0].set_value(opt).run()
                self.assertFalse(at.exception, f"Demo mode exception on {opt}: {at.exception}")
                all_md = " ".join(m.value for m in at.markdown)
                all_err = " ".join(e.value for e in at.error)
                all_warn = " ".join(w.value for w in at.warning)
                self.assertIn("DEMO MODE", all_md, f"Missing DEMO MODE header on {opt}")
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
                    self.assertIn("Unavailable (Demo Mode)", all_md)
                    self.assertIn("UNAVAILABLE (DEMO)", all_md)
                elif "Human Approval" in opt:
                    # Real Approve/Reject buttons MUST be disabled in demo mode
                    real_app = next(b for b in at.button if b.key == "btn_approve_demo-act-pending-01")
                    real_rej = next(b for b in at.button if b.key == "btn_reject_demo-act-pending-01")
                    self.assertTrue(real_app.disabled)
                    self.assertTrue(real_rej.disabled)

                    # Preview button updates ONLY temporary session state (no DB/HTTP!)
                    preview_btn = next(b for b in at.button if b.key == "btn_demo_approve_demo-act-pending-01")
                    self.assertFalse(preview_btn.disabled)
                    preview_btn.click().run()
                    self.assertFalse(at.exception)
                    demo_snap = at.session_state["demo_snapshot"]
                    row = demo_snap.executions[demo_snap.executions["action_id"] == "demo-act-pending-01"].iloc[0]
                    self.assertEqual(row["status"], "approved_and_executed")
                    self.assertIn("DEMO SESSION PREVIEW", str(row["review_note"]))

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
                    self.assertIn("DEMO (DISABLED)", all_md)
                    self.assertIn("SYNTHETIC DEMO", all_md)
                    self.assertIn("Disabled in Public Demo", all_md)
                    self.assertIn("Synthetic Demo Data", all_md)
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
            self.assertIn("DEMO MODE", " ".join(m.value for m in at.sidebar.markdown))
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


if __name__ == "__main__":
    unittest.main()
