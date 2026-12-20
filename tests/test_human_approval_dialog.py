"""Tests for the st.dialog confirmation popup modal on the Human Approval page."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock

from streamlit.testing.v1 import AppTest

from backend.agents.orchestration_agent import OrchestrationAgent
from backend.database import Database
from backend.models import ScenarioType, WorkflowSyncStatus
from backend.simulator.machine_simulator import MachineSimulator
from frontend.pages import human_approval
from frontend.utils.api_client import APIResult
from frontend.utils.database import FactoryDataLoader, filter_valid_snapshot


def _run_human_approval_app(snapshot, api_client, backend_online: bool = True):
    """Run human_approval.render inside a minimal AppTest harness."""

    def _entry():
        import streamlit as st
        from frontend.pages import human_approval as ha

        ha.render(
            snapshot=st.session_state["_test_snapshot"],
            api_client=st.session_state["_test_client"],
            backend_online=st.session_state["_test_online"],
        )

    at = AppTest.from_function(_entry, default_timeout=20)
    at.session_state["_test_snapshot"] = snapshot
    at.session_state["_test_client"] = api_client
    at.session_state["_test_online"] = backend_online
    return at


class TestHumanApprovalDialog(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmpdir.name) / "dialog_test.db"
        self.db = Database(db_path=self.db_path)
        self.orch = OrchestrationAgent(db=self.db)
        sim = MachineSimulator()
        self.res = self.orch.run_pipeline(
            sim.generate_reading(ScenarioType.CRITICAL, machine_id="CNC-DLG-01", seed=42),
            trigger_id="wf-dlg-01",
        )
        self.action_id = self.res.decision.action_id
        # Register Wait callback so the n8n-linked action is ready for human review in dialog tests.
        self.db.upsert_workflow_approval(
            action_id=self.action_id,
            trigger_id="wf-dlg-01",
            execution_id="exec-dlg-01",
            resume_url="http://127.0.0.1:5678/webhook-waiting/exec-dlg-01?sig=test",
            workflow_sync_status=WorkflowSyncStatus.WAITING_FOR_APPROVAL,
        )
        self.snapshot = filter_valid_snapshot(
            FactoryDataLoader(db_path=self.db_path).load_snapshot()
        )

    def tearDown(self) -> None:
        self._tmpdir.cleanup()

    def _make_mock_client(self, approve_ok=None, reject_ok=None) -> MagicMock:
        client = MagicMock()
        client.base_url = "http://127.0.0.1:8000"
        client.approve_action.return_value = approve_ok or APIResult(
            ok=True,
            status_code=200,
            data={
                "action_id": self.action_id,
                "status": "approved_and_executed",
                "executed": True,
                "n8n_sync_status": "resumed_approved",
                "n8n_resumed": True,
                "n8n_sync_message": f"n8n Wait node for action '{self.action_id}' resumed.",
            },
        )
        client.reject_action.return_value = reject_ok or APIResult(
            ok=True,
            status_code=200,
            data={
                "action_id": self.action_id,
                "status": "rejected",
                "executed": False,
                "n8n_sync_status": "resumed_rejected",
                "n8n_resumed": True,
                "n8n_sync_message": f"n8n Wait node for action '{self.action_id}' resumed.",
            },
        )
        return client

    def test_approve_dialog_shows_fields_and_cancel_does_not_call_api(self) -> None:
        client = self._make_mock_client()
        at = _run_human_approval_app(self.snapshot, client).run()
        self.assertFalse(at.exception)

        approve_btn = next(b for b in at.button if b.key == f"btn_approve_{self.action_id}")
        approve_btn.click().run()
        self.assertFalse(at.exception)

        # Verify st.dialog opened with required details and NO inline st.warning banner
        self.assertEqual(len(at.warning), 0)
        confirm_btn = next(b for b in at.button if b.key == f"dlg_confirm_{self.action_id}_approve")
        cancel_btn = next(b for b in at.button if b.key == f"dlg_cancel_{self.action_id}_approve")
        self.assertEqual(confirm_btn.label, "Confirm Approval")
        self.assertEqual(cancel_btn.label, "Cancel")

        all_md = " ".join(m.value for m in at.markdown)
        self.assertIn("CNC-DLG-01", all_md)
        self.assertIn(self.action_id, all_md)
        self.assertIn("APPROVE", all_md)
        self.assertIn("Risk", all_md)
        self.assertTrue(any(t.key == f"dlg_reviewer_{self.action_id}_approve" for t in at.text_input))
        self.assertTrue(any(t.key == f"dlg_note_{self.action_id}_approve" for t in at.text_input))

        # Click Cancel -> dialog closes, zero API calls
        cancel_btn.click().run()
        self.assertFalse(at.exception)
        client.approve_action.assert_not_called()
        client.reject_action.assert_not_called()
        self.assertNotIn("pending_confirmation", at.session_state)

    def test_approve_dialog_confirm_calls_approve_action_with_edited_inputs(self) -> None:
        client = self._make_mock_client()
        at = _run_human_approval_app(self.snapshot, client).run()
        next(b for b in at.button if b.key == f"btn_approve_{self.action_id}").click().run()

        rev_input = next(t for t in at.text_input if t.key == f"dlg_reviewer_{self.action_id}_approve")
        note_input = next(t for t in at.text_input if t.key == f"dlg_note_{self.action_id}_approve")
        rev_input.set_value("qa_lead")
        note_input.set_value("Verified thermal spike")
        next(b for b in at.button if b.key == f"dlg_confirm_{self.action_id}_approve").click().run()

        self.assertFalse(at.exception)
        client.approve_action.assert_called_once_with(
            action_id=self.action_id,
            reviewer="qa_lead",
            note="Verified thermal spike",
        )
        client.reject_action.assert_not_called()
        self.assertTrue(len(at.success) >= 1)
        self.assertNotIn("pending_confirmation", at.session_state)

    def test_reject_dialog_cancel_and_confirm_calls_reject_action(self) -> None:
        client = self._make_mock_client()
        at = _run_human_approval_app(self.snapshot, client).run()
        next(b for b in at.button if b.key == f"btn_reject_{self.action_id}").click().run()
        self.assertFalse(at.exception)

        confirm_btn = next(b for b in at.button if b.key == f"dlg_confirm_{self.action_id}_reject")
        cancel_btn = next(b for b in at.button if b.key == f"dlg_cancel_{self.action_id}_reject")
        self.assertEqual(confirm_btn.label, "Confirm Rejection")
        self.assertEqual(cancel_btn.label, "Cancel")

        # Confirm rejection calls reject_action ONLY
        confirm_btn.click().run()
        self.assertFalse(at.exception)
        client.reject_action.assert_called_once()
        client.approve_action.assert_not_called()
        self.assertEqual(client.reject_action.call_args.kwargs["action_id"], self.action_id)
        self.assertTrue(len(at.success) >= 1)

    def test_sync_failure_displays_error_banner_not_false_success(self) -> None:
        client = self._make_mock_client(
            approve_ok=APIResult(
                ok=True,
                status_code=200,
                data={
                    "action_id": self.action_id,
                    "status": "approved_and_executed",
                    "executed": True,
                    "n8n_sync_status": "sync_failed",
                    "n8n_resumed": False,
                    "n8n_sync_message": "n8n is offline.",
                },
            )
        )
        at = _run_human_approval_app(self.snapshot, client).run()
        next(b for b in at.button if b.key == f"btn_approve_{self.action_id}").click().run()
        next(b for b in at.button if b.key == f"dlg_confirm_{self.action_id}_approve").click().run()

        self.assertFalse(at.exception)
        self.assertEqual(len(at.success), 0)
        self.assertTrue(any("did NOT resume" in e.value for e in at.error))

    def test_buttons_disabled_while_waiting_for_n8n_registration(self) -> None:
        self.db.upsert_workflow_approval(
            action_id=self.action_id,
            trigger_id="wf-dlg-01",
            workflow_sync_status=WorkflowSyncStatus.UNLINKED,
        )
        # Clear resume_url directly on this isolated test DB to simulate unlinked pending state.
        with self.db._connect() as conn:
            conn.execute(
                "UPDATE workflow_approvals SET resume_url = NULL WHERE action_id = ?",
                (self.action_id,),
            )
        snap = filter_valid_snapshot(FactoryDataLoader(db_path=self.db_path).load_snapshot())
        client = self._make_mock_client()
        at = _run_human_approval_app(snap, client).run()

        self.assertFalse(at.exception)
        approve_btn = next(b for b in at.button if b.key == f"btn_approve_{self.action_id}")
        reject_btn = next(b for b in at.button if b.key == f"btn_reject_{self.action_id}")
        self.assertTrue(approve_btn.disabled)
        self.assertTrue(reject_btn.disabled)
        all_md = " ".join(m.value for m in at.markdown)
        self.assertIn("Waiting for n8n registration", all_md)
        self.assertNotIn("Waiting at n8n Wait Node", all_md)
        self.assertNotIn("Approval available", all_md)

    def test_buttons_enabled_after_wait_registration_shows_ready_statuses(self) -> None:
        client = self._make_mock_client()
        at = _run_human_approval_app(self.snapshot, client).run()

        self.assertFalse(at.exception)
        approve_btn = next(b for b in at.button if b.key == f"btn_approve_{self.action_id}")
        reject_btn = next(b for b in at.button if b.key == f"btn_reject_{self.action_id}")
        self.assertFalse(approve_btn.disabled)
        self.assertFalse(reject_btn.disabled)
        all_md = " ".join(m.value for m in at.markdown)
        self.assertIn("Waiting at n8n Wait Node", all_md)
        self.assertIn("Approval available", all_md)

    def test_buttons_disabled_when_n8n_sync_failed_or_expired(self) -> None:
        for bad_status in (WorkflowSyncStatus.SYNC_FAILED, WorkflowSyncStatus.EXPIRED):
            with self.subTest(status=bad_status.value):
                self.db.upsert_workflow_approval(
                    action_id=self.action_id,
                    trigger_id="wf-dlg-01",
                    workflow_sync_status=bad_status,
                    last_error="callback unreachable" if bad_status == WorkflowSyncStatus.SYNC_FAILED else None,
                )
                snap = filter_valid_snapshot(FactoryDataLoader(db_path=self.db_path).load_snapshot())
                at = _run_human_approval_app(snap, self._make_mock_client()).run()

                self.assertFalse(at.exception)
                approve_btn = next(b for b in at.button if b.key == f"btn_approve_{self.action_id}")
                reject_btn = next(b for b in at.button if b.key == f"btn_reject_{self.action_id}")
                self.assertTrue(approve_btn.disabled)
                self.assertTrue(reject_btn.disabled)
                all_md = " ".join(m.value for m in at.markdown)
                self.assertIn("n8n synchronization failed", all_md)
                self.assertNotIn("Approval available", all_md)

    def test_standalone_action_without_trigger_id_remains_approvable(self) -> None:
        standalone = self.orch.run_pipeline(
            MachineSimulator().generate_reading(ScenarioType.CRITICAL, machine_id="CNC-SOLO-01", seed=77),
        )
        solo_id = standalone.decision.action_id
        snap = filter_valid_snapshot(FactoryDataLoader(db_path=self.db_path).load_snapshot())
        at = _run_human_approval_app(snap, self._make_mock_client()).run()

        self.assertFalse(at.exception)
        approve_btn = next(b for b in at.button if b.key == f"btn_approve_{solo_id}")
        reject_btn = next(b for b in at.button if b.key == f"btn_reject_{solo_id}")
        self.assertFalse(approve_btn.disabled)
        self.assertFalse(reject_btn.disabled)
        all_md = " ".join(m.value for m in at.markdown)
        self.assertIn("Standalone Mode (Not Linked to n8n)", all_md)
        self.assertIn("Approval available", all_md)


if __name__ == "__main__":
    unittest.main()
