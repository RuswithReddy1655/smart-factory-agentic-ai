"""Comprehensive tests for website-to-n8n human approval Wait-node synchronization."""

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

import requests
import uvicorn

from backend.agents.orchestration_agent import OrchestrationAgent
from backend.config import N8nConfig, NvidiaConfig
from backend.database import Database
from backend.main import create_app
from backend.models import ActionStatus, ScenarioType, WorkflowSyncStatus
from backend.services.n8n_service import (
    N8nWorkflowService,
    WaitRegistrationConflictError,
    WaitRegistrationError,
    WaitRegistrationNotFoundError,
)
from backend.services.nvidia_service import NvidiaMaintenanceService
from backend.simulator.machine_simulator import MachineSimulator
from frontend.utils.database import FactoryDataLoader


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _fake_resp(status_code: int, body=None, text: str = "") -> SimpleNamespace:
    r = SimpleNamespace(status_code=status_code, text=text)
    r.json = lambda: body if body is not None else (_ for _ in ()).throw(ValueError("no json"))
    return r


class TestN8nApprovalSyncEndToEnd(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmpdir.name) / "sync_test.db"
        self.port = _find_free_port()
        self.base_url = f"http://127.0.0.1:{self.port}"
        self.http_mock = MagicMock()
        self.http_mock.get.return_value = _fake_resp(200, {"status": "ok"})
        self.http_mock.post.return_value = _fake_resp(200, {"resumed": True})

        self.n8n_config = N8nConfig(
            webhook_url="http://127.0.0.1:5678/webhook/smart-factory",
            health_url="http://127.0.0.1:5678/healthz",
            auth_token="shared-sync-secret-xyz",
            timeout_seconds=5.0,
            duplicate_cooldown_seconds=0.0,
        )
        self.n8n_svc = N8nWorkflowService(
            config=self.n8n_config,
            http_session=self.http_mock,
        )
        self.app = create_app(
            db_path=self.db_path,
            nvidia_service=NvidiaMaintenanceService(config=NvidiaConfig(api_key="", enabled=False)),
            n8n_service=self.n8n_svc,
        )
        config = uvicorn.Config(self.app, host="127.0.0.1", port=self.port, log_level="warning")
        self.server = uvicorn.Server(config)
        self.thread = threading.Thread(target=self.server.run, daemon=True)
        self.thread.start()
        for _ in range(50):
            try:
                if requests.get(f"{self.base_url}/health", timeout=0.5).status_code == 200:
                    break
            except requests.RequestException:
                time.sleep(0.05)

    def tearDown(self) -> None:
        self.server.should_exit = True
        self.thread.join(timeout=5.0)
        self._tmpdir.cleanup()

    def _create_critical_action(self, machine_id: str, trigger_id: str, seed: int) -> str:
        resp = requests.post(
            f"{self.base_url}/agents/run",
            json={
                "machine_id": machine_id,
                "scenario": "critical",
                "seed": seed,
                "trigger_id": trigger_id,
            },
            timeout=5,
        )
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(data["execution"]["status"], ActionStatus.PENDING_APPROVAL.value)
        self.assertFalse(data["execution"]["executed"])
        self.assertEqual(data["trigger_id"], trigger_id)
        return data["decision"]["action_id"]

    def _register_wait(self, action_id: str, trigger_id: str, resume_url: str, token: str = "shared-sync-secret-xyz"):
        return requests.post(
            f"{self.base_url}/workflow/register-wait",
            json={
                "action_id": action_id,
                "trigger_id": trigger_id,
                "execution_id": f"n8n-exec-{trigger_id}",
                "resume_url": resume_url,
            },
            headers={"X-Webhook-Token": token} if token else {},
            timeout=5,
        )

    def test_approve_resumes_only_matching_wait_node_and_hides_resume_url(self) -> None:
        act1 = self._create_critical_action("CNC-01", "wf-111", seed=1)
        act2 = self._create_critical_action("CNC-02", "wf-222", seed=2)
        url1 = "http://127.0.0.1:5678/webhook-waiting/exec-111?sig=secretA"
        url2 = "http://127.0.0.1:5678/webhook-waiting/exec-222?sig=secretB"

        r1 = self._register_wait(act1, "wf-111", url1)
        r2 = self._register_wait(act2, "wf-222", url2)
        self.assertEqual(r1.status_code, 200)
        self.assertEqual(r2.status_code, 200)
        self.assertNotIn("secretA", r1.text)
        self.assertNotIn("secretB", r2.text)

        # Approve ONLY act1
        app_resp = requests.post(
            f"{self.base_url}/actions/{act1}/approve",
            json={"reviewer": "shift_lead", "note": "Verified overheating"},
            timeout=5,
        )
        self.assertEqual(app_resp.status_code, 200)
        body = app_resp.json()
        self.assertEqual(body["status"], "approved_and_executed")
        self.assertTrue(body["executed"])
        self.assertTrue(body["n8n_resumed"])
        self.assertEqual(body["n8n_sync_status"], "resumed_approved")
        self.assertEqual(body["trigger_id"], "wf-111")
        self.assertNotIn("secretA", json.dumps(body))

        # Only url1 was called, NEVER url2!
        self.assertEqual(self.http_mock.post.call_count, 1)
        call_url = self.http_mock.post.call_args.args[0]
        call_json = self.http_mock.post.call_args.kwargs["json"]
        self.assertEqual(call_url, url1)
        self.assertEqual(call_json["action_id"], act1)
        self.assertEqual(call_json["trigger_id"], "wf-111")
        self.assertEqual(call_json["decision"], "approve")
        self.assertTrue(call_json["approved"])
        self.assertFalse(call_json["rejected"])
        self.assertEqual(call_json["reviewer"], "shift_lead")
        self.assertEqual(call_json["note"], "Verified overheating")

        # Duplicate approve returns 409 and does NOT call n8n a second time
        dup = requests.post(f"{self.base_url}/actions/{act1}/approve", json={"reviewer": "other"}, timeout=5)
        self.assertEqual(dup.status_code, 409)
        self.assertEqual(self.http_mock.post.call_count, 1)

        # Status endpoint shows 1 waiting (act2) and zero resume URLs leaked
        st = requests.get(f"{self.base_url}/workflow/status", timeout=5)
        self.assertEqual(st.status_code, 200)
        self.assertEqual(st.json()["pending_waits"], 1)
        self.assertNotIn("secretA", st.text)
        self.assertNotIn("secretB", st.text)

        # Read-only dashboard loader NEVER loads resume_url column
        snap = FactoryDataLoader(db_path=self.db_path).load_snapshot()
        self.assertNotIn("resume_url", snap.workflow_approvals.columns)
        self.assertNotIn("secretA", snap.workflow_approvals.to_json())
        self.assertNotIn("secretB", snap.workflow_approvals.to_json())

    def test_reject_resumes_matching_wait_node_without_executing(self) -> None:
        act = self._create_critical_action("CNC-03", "wf-333", seed=3)
        url = "http://127.0.0.1:5678/webhook-waiting/exec-333?sig=secretC"
        self.assertEqual(self._register_wait(act, "wf-333", url).status_code, 200)

        rej = requests.post(
            f"{self.base_url}/actions/{act}/reject",
            json={"reviewer": "plant_mgr", "note": "Sensor check first"},
            timeout=5,
        )
        self.assertEqual(rej.status_code, 200)
        body = rej.json()
        self.assertEqual(body["status"], "rejected")
        self.assertFalse(body["executed"])
        self.assertIsNone(body["executed_at"])
        self.assertTrue(body["n8n_resumed"])
        self.assertEqual(body["n8n_sync_status"], "resumed_rejected")

        call_json = self.http_mock.post.call_args.kwargs["json"]
        self.assertEqual(call_json["decision"], "reject")
        self.assertFalse(call_json["approved"])
        self.assertTrue(call_json["rejected"])
        self.assertFalse(call_json["executed"])
        self.assertEqual(call_json["note"], "Sensor check first")

        # Duplicate reject returns 409
        dup = requests.post(f"{self.base_url}/actions/{act}/reject", json={"reviewer": "x"}, timeout=5)
        self.assertEqual(dup.status_code, 409)

    def test_security_auth_ssrf_mismatch_and_unknown_action(self) -> None:
        act = self._create_critical_action("CNC-04", "wf-444", seed=4)

        # Wrong/missing token -> 401
        self.assertEqual(
            self._register_wait(act, "wf-444", "http://127.0.0.1:5678/webhook-waiting/1", token="wrong").status_code,
            401,
        )
        # External SSRF host -> 400
        self.assertEqual(
            self._register_wait(act, "wf-444", "http://evil.example.com/steal").status_code,
            400,
        )
        # Unknown action_id -> 404
        self.assertEqual(
            self._register_wait("act-unknown", "wf-999", "http://127.0.0.1:5678/webhook-waiting/2").status_code,
            404,
        )
        # Mismatched trigger_id -> 409
        self.assertEqual(
            self._register_wait(act, "wf-WRONG", "http://127.0.0.1:5678/webhook-waiting/3").status_code,
            409,
        )
        # Approving unknown action_id -> 404 and zero outbound n8n calls
        self.assertEqual(
            requests.post(f"{self.base_url}/actions/act-missing/approve", json={"reviewer": "op"}, timeout=5).status_code,
            404,
        )
        self.http_mock.post.assert_not_called()

    def test_expired_offline_timeout_and_already_resumed_handling(self) -> None:
        # 1. Expired (404)
        a1 = self._create_critical_action("CNC-05", "wf-exp", seed=5)
        self._register_wait(a1, "wf-exp", "http://127.0.0.1:5678/webhook-waiting/exp?tok=TOPSECRET")
        self.http_mock.post.return_value = _fake_resp(404, None, "expired")
        r1 = requests.post(f"{self.base_url}/actions/{a1}/approve", json={"reviewer": "op"}, timeout=5).json()
        self.assertFalse(r1["n8n_resumed"])
        self.assertEqual(r1["n8n_sync_status"], "expired")
        self.assertNotIn("TOPSECRET", json.dumps(r1))

        # 2. Offline (ConnectionError)
        a2 = self._create_critical_action("CNC-06", "wf-off", seed=6)
        self._register_wait(a2, "wf-off", "http://127.0.0.1:5678/webhook-waiting/off?tok=OFFSECRET")
        self.http_mock.post.side_effect = requests.exceptions.ConnectionError(
            "Failed connecting to http://127.0.0.1:5678/webhook-waiting/off?tok=OFFSECRET"
        )
        r2 = requests.post(f"{self.base_url}/actions/{a2}/reject", json={"reviewer": "op"}, timeout=5).json()
        self.assertFalse(r2["n8n_resumed"])
        self.assertEqual(r2["n8n_sync_status"], "sync_failed")
        self.assertFalse(r2["executed"])
        self.assertNotIn("OFFSECRET", json.dumps(r2))

        # 3. Timeout
        a3 = self._create_critical_action("CNC-07", "wf-to", seed=7)
        self._register_wait(a3, "wf-to", "http://127.0.0.1:5678/webhook-waiting/to")
        self.http_mock.post.side_effect = requests.exceptions.ReadTimeout("timed out")
        r3 = requests.post(f"{self.base_url}/actions/{a3}/approve", json={"reviewer": "op"}, timeout=5).json()
        self.assertFalse(r3["n8n_resumed"])
        self.assertEqual(r3["n8n_sync_status"], "sync_failed")

        # 4. Already resumed (409 from n8n)
        a4 = self._create_critical_action("CNC-08", "wf-dup", seed=8)
        self._register_wait(a4, "wf-dup", "http://127.0.0.1:5678/webhook-waiting/dup")
        self.http_mock.post.side_effect = None
        self.http_mock.post.return_value = _fake_resp(409, None, "already resumed")
        r4 = requests.post(f"{self.base_url}/actions/{a4}/approve", json={"reviewer": "op"}, timeout=5).json()
        self.assertFalse(r4["n8n_resumed"])
        self.assertEqual(r4["n8n_sync_status"], "already_resumed")

    def test_resume_base_url_rewrite_for_docker_networking(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db = Database(db_path=Path(tmpdir) / "rw.db")
            orch = OrchestrationAgent(db=db)
            sim = MachineSimulator()
            res = orch.run_pipeline(
                sim.generate_reading(ScenarioType.CRITICAL, machine_id="CNC-RW", seed=9),
                trigger_id="wf-rw",
            )
            http = MagicMock()
            http.post.return_value = _fake_resp(200, {"ok": True})
            svc = N8nWorkflowService(
                config=N8nConfig(
                    webhook_url="http://127.0.0.1:5678/webhook/smart-factory",
                    resume_base_url="http://127.0.0.1:5678",
                ),
                db=db,
                http_session=http,
            )
            svc.register_wait_callback(
                action_id=res.decision.action_id,
                trigger_id="wf-rw",
                resume_url="http://n8n:5678/webhook-waiting/abc?sig=123",
            )
            updated = orch.approve_action(res.decision.action_id, reviewer="lead")
            synced = svc.resume_workflow_for_action(
                action_id=res.decision.action_id,
                decision="approve",
                reviewer="lead",
                note="ok",
                execution=updated,
            )
            self.assertTrue(synced.n8n_resumed)
            self.assertEqual(
                http.post.call_args.args[0],
                "http://127.0.0.1:5678/webhook-waiting/abc?sig=123",
            )
            self.assertFalse(http.post.call_args.kwargs["allow_redirects"])

    def test_allowed_resume_hosts_cloudflare_local_docker_and_ssrf_blocks(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db = Database(db_path=Path(tmpdir) / "hosts.db")
            orch = OrchestrationAgent(db=db)
            sim = MachineSimulator()
            http = MagicMock()
            http.post.return_value = _fake_resp(200, {"ok": True})
            svc = N8nWorkflowService(
                config=N8nConfig(
                    webhook_url="https://other-tunnel.trycloudflare.com/webhook/smart-factory",
                    allowed_resume_hosts=(
                        "127.0.0.1",
                        "localhost",
                        "host.docker.internal",
                        "n8n",
                        "chuck-neo-laser-gnu.trycloudflare.com",
                    ),
                ),
                db=db,
                http_session=http,
            )

            valid_urls = [
                "http://127.0.0.1:5678/webhook-waiting/1",
                "http://localhost:5678/form-waiting/2",
                "http://host.docker.internal:5678/webhook-waiting/3",
                "https://chuck-neo-laser-gnu.trycloudflare.com/form-waiting/4?tok=abc",
            ]
            for idx, url in enumerate(valid_urls):
                with self.subTest(valid_url=url):
                    res = orch.run_pipeline(
                        sim.generate_reading(ScenarioType.CRITICAL, machine_id=f"CNC-{idx}", seed=idx + 10),
                        trigger_id=f"wf-valid-{idx}",
                    )
                    reg = svc.register_wait_callback(
                        action_id=res.decision.action_id,
                        trigger_id=f"wf-valid-{idx}",
                        execution_id=f"exec-{idx}",
                        resume_url=url,
                    )
                    self.assertTrue(reg.registered)

            bad_res = orch.run_pipeline(
                sim.generate_reading(ScenarioType.CRITICAL, machine_id="CNC-BAD", seed=99),
                trigger_id="wf-bad",
            )
            invalid_urls = [
                "https://evil.example.com/webhook-waiting/1",
                "http://169.254.169.254/latest/meta-data/",
                "ftp://127.0.0.1:5678/webhook-waiting/1",
                "http://user:pass@127.0.0.1:5678/webhook-waiting/1",
                "http://127.0.0.1:5678/webhook-waiting/1#frag",
                "http://127.0.0.1:99999/webhook-waiting/1",
                "http://127.0.0.1:5678/not-a-wait-path/1",
                "http://127.0.0.1:5678/webhook-waiting/1 bad",
                "",
            ]
            for bad_url in invalid_urls:
                with self.subTest(invalid_url=bad_url):
                    with self.assertRaises(WaitRegistrationError):
                        svc.register_wait_callback(
                            action_id=bad_res.decision.action_id,
                            trigger_id="wf-bad",
                            execution_id="exec-bad",
                            resume_url=bad_url,
                        )

            # Missing/blank trigger_id rejected for linked Wait callback
            for bad_trig in (None, "", "   "):
                with self.subTest(bad_trigger_id=bad_trig):
                    with self.assertRaises(WaitRegistrationError):
                        svc.register_wait_callback(
                            action_id=bad_res.decision.action_id,
                            trigger_id=bad_trig,
                            execution_id="exec-bad",
                            resume_url="http://127.0.0.1:5678/webhook-waiting/ok",
                        )

    def test_form_waiting_url_sends_form_data_and_blocks_redirects(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db = Database(db_path=Path(tmpdir) / "form.db")
            orch = OrchestrationAgent(db=db)
            sim = MachineSimulator()
            res = orch.run_pipeline(
                sim.generate_reading(ScenarioType.CRITICAL, machine_id="CNC-FORM", seed=21),
                trigger_id="wf-form-1",
            )
            http = MagicMock()
            http.post.return_value = _fake_resp(200, None, "Form submitted")
            svc = N8nWorkflowService(
                config=N8nConfig(
                    webhook_url="https://chuck-neo-laser-gnu.trycloudflare.com/webhook/smart-factory",
                    resume_base_url="http://127.0.0.1:5678",
                ),
                db=db,
                http_session=http,
            )
            svc.register_wait_callback(
                action_id=res.decision.action_id,
                trigger_id="wf-form-1",
                execution_id="exec-form-1",
                resume_url="https://chuck-neo-laser-gnu.trycloudflare.com/form-waiting/exec-form-1?token=formsecret",
            )
            updated = orch.approve_action(res.decision.action_id, reviewer="lead", note="Approved in UI")
            synced = svc.resume_workflow_for_action(
                action_id=res.decision.action_id,
                decision="approve",
                reviewer="lead",
                note="Approved in UI",
                execution=updated,
            )
            self.assertTrue(synced.n8n_resumed)
            self.assertEqual(synced.n8n_sync_status, WorkflowSyncStatus.RESUMED_APPROVED)
            call_kwargs = http.post.call_args.kwargs
            self.assertIn("data", call_kwargs)
            self.assertNotIn("json", call_kwargs)
            self.assertFalse(call_kwargs["allow_redirects"])
            self.assertEqual(call_kwargs["data"]["decision"], "approve")
            self.assertEqual(call_kwargs["data"]["reviewer"], "lead")
            self.assertEqual(call_kwargs["data"]["trigger_id"], "wf-form-1")
            self.assertEqual(
                http.post.call_args.args[0],
                "http://127.0.0.1:5678/form-waiting/exec-form-1?token=formsecret",
            )

            # Verify 302 redirect is NOT treated as success
            res2 = orch.run_pipeline(
                sim.generate_reading(ScenarioType.CRITICAL, machine_id="CNC-REDIR", seed=22),
                trigger_id="wf-redir-1",
            )
            http.post.return_value = _fake_resp(302, None, "redirect")
            svc.register_wait_callback(
                action_id=res2.decision.action_id,
                trigger_id="wf-redir-1",
                execution_id="exec-redir-1",
                resume_url="https://chuck-neo-laser-gnu.trycloudflare.com/form-waiting/exec-redir-1?token=redirsecret",
            )
            rej = orch.reject_action(res2.decision.action_id, reviewer="mgr")
            synced2 = svc.resume_workflow_for_action(
                action_id=res2.decision.action_id,
                decision="reject",
                reviewer="mgr",
                note="nope",
                execution=rej,
            )
            self.assertFalse(synced2.n8n_resumed)
            self.assertEqual(synced2.n8n_sync_status, WorkflowSyncStatus.SYNC_FAILED)
            self.assertNotIn("redirsecret", synced2.n8n_sync_message or "")

    def test_approve_and_reject_blocked_until_wait_registration_completes(self) -> None:
        act = self._create_critical_action("CNC-RACE-01", "wf-race-1", seed=31)

        # Before register-wait completes, approve and reject both return 409 and keep action pending.
        early_app = requests.post(
            f"{self.base_url}/actions/{act}/approve",
            json={"reviewer": "op", "note": "too early"},
            timeout=5,
        )
        self.assertEqual(early_app.status_code, 409)
        self.assertIn("waiting for n8n Wait node registration", early_app.json()["detail"])

        early_rej = requests.post(
            f"{self.base_url}/actions/{act}/reject",
            json={"reviewer": "op", "note": "too early"},
            timeout=5,
        )
        self.assertEqual(early_rej.status_code, 409)
        self.http_mock.post.assert_not_called()

        # Failed registration (disallowed host) must NOT unlock approval.
        bad_reg = self._register_wait(act, "wf-race-1", "http://evil.example.com/webhook-waiting/1")
        self.assertEqual(bad_reg.status_code, 400)
        still_blocked = requests.post(
            f"{self.base_url}/actions/{act}/approve",
            json={"reviewer": "op"},
            timeout=5,
        )
        self.assertEqual(still_blocked.status_code, 409)
        self.assertEqual(
            Database(db_path=self.db_path).get_execution_by_action_id(act).status,
            ActionStatus.PENDING_APPROVAL,
        )

        # Valid registration unlocks approval and duplicate identical registration is idempotent.
        wait_url = "http://127.0.0.1:5678/webhook-waiting/race-1?sig=raceSig"
        reg1 = self._register_wait(act, "wf-race-1", wait_url)
        reg2 = self._register_wait(act, "wf-race-1", wait_url)
        self.assertEqual(reg1.status_code, 200)
        self.assertEqual(reg2.status_code, 200)
        self.assertTrue(reg2.json()["registered"])

        db = Database(db_path=self.db_path)
        wait_audits = [
            a for a in db.get_audit_logs(limit=50)
            if a.event_type == "n8n_wait_registered" and a.action_id == act
        ]
        self.assertEqual(len(wait_audits), 1)

        # Now approval succeeds and resumes the registered Wait callback.
        ok_app = requests.post(
            f"{self.base_url}/actions/{act}/approve",
            json={"reviewer": "shift_lead", "note": "registered first"},
            timeout=5,
        )
        self.assertEqual(ok_app.status_code, 200)
        body = ok_app.json()
        self.assertEqual(body["status"], "approved_and_executed")
        self.assertTrue(body["executed"])
        self.assertTrue(body["n8n_resumed"])
        self.assertEqual(body["n8n_sync_status"], "resumed_approved")
        self.assertEqual(self.http_mock.post.call_count, 1)

        # Duplicate approval returns 409 and never calls n8n again.
        dup_app = requests.post(
            f"{self.base_url}/actions/{act}/approve",
            json={"reviewer": "shift_lead"},
            timeout=5,
        )
        self.assertEqual(dup_app.status_code, 409)
        self.assertEqual(self.http_mock.post.call_count, 1)

    def test_sync_failed_or_expired_blocks_review_and_standalone_stays_allowed(self) -> None:
        # Linked action marked sync_failed stays blocked from accidental approval.
        failed_act = self._create_critical_action("CNC-FAIL-01", "wf-fail-1", seed=32)
        db = Database(db_path=self.db_path)
        db.upsert_workflow_approval(
            action_id=failed_act,
            trigger_id="wf-fail-1",
            workflow_sync_status=WorkflowSyncStatus.SYNC_FAILED,
            last_error="n8n unreachable",
        )
        res_fail = requests.post(
            f"{self.base_url}/actions/{failed_act}/approve",
            json={"reviewer": "op"},
            timeout=5,
        )
        self.assertEqual(res_fail.status_code, 409)
        self.assertIn("n8n synchronization failed", res_fail.json()["detail"])
        self.assertEqual(
            db.get_execution_by_action_id(failed_act).status,
            ActionStatus.PENDING_APPROVAL,
        )

        # Standalone action (no trigger_id) remains approvable without Wait registration.
        solo_resp = requests.post(
            f"{self.base_url}/agents/run",
            json={"machine_id": "CNC-SOLO-01", "scenario": "critical", "seed": 33},
            timeout=5,
        )
        self.assertEqual(solo_resp.status_code, 200)
        solo_id = solo_resp.json()["decision"]["action_id"]
        solo_app = requests.post(
            f"{self.base_url}/actions/{solo_id}/approve",
            json={"reviewer": "op", "note": "standalone review"},
            timeout=5,
        )
        self.assertEqual(solo_app.status_code, 200)
        self.assertEqual(solo_app.json()["status"], "approved_and_executed")
        self.assertEqual(solo_app.json()["n8n_sync_status"], "unlinked")
        self.http_mock.post.assert_not_called()


if __name__ == "__main__":
    unittest.main()
