"""End-to-end HTTP tests for the FastAPI endpoints using a live local Uvicorn server."""

from __future__ import annotations

import socket
import tempfile
import threading
import time
import unittest
from pathlib import Path

import requests
import uvicorn

from backend.config import NvidiaConfig
from backend.main import create_app
from backend.services.nvidia_service import NvidiaMaintenanceService


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class TestFastAPIEndpoints(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._tmpdir = tempfile.TemporaryDirectory()
        db_path = Path(cls._tmpdir.name) / "api_test.db"
        cls.port = _find_free_port()
        cls.base_url = f"http://127.0.0.1:{cls.port}"

        app = create_app(
            db_path=db_path,
            nvidia_service=NvidiaMaintenanceService(config=NvidiaConfig(api_key="", enabled=False)),
        )
        config = uvicorn.Config(app, host="127.0.0.1", port=cls.port, log_level="warning")
        cls.server = uvicorn.Server(config)
        cls.thread = threading.Thread(target=cls.server.run, daemon=True)
        cls.thread.start()

        deadline = time.time() + 5.0
        while time.time() < deadline:
            try:
                resp = requests.get(f"{cls.base_url}/health", timeout=0.5)
                if resp.status_code == 200:
                    break
            except requests.RequestException:
                time.sleep(0.05)
        else:
            raise RuntimeError("Test Uvicorn server did not start in time.")

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.should_exit = True
        cls.thread.join(timeout=5.0)
        cls._tmpdir.cleanup()

    def test_health_endpoint(self) -> None:
        resp = requests.get(f"{self.base_url}/health", timeout=5)
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(data["status"], "ok")
        self.assertEqual(data["database_status"], "connected")

    def test_simulate_sensor_data_and_run_agents_workflow(self) -> None:
        # 1. Simulate a normal reading
        sim_resp = requests.post(
            f"{self.base_url}/machine/simulate",
            json={"machine_id": "CNC-API-01", "scenario": "normal", "seed": 100},
            timeout=5,
        )
        self.assertEqual(sim_resp.status_code, 201)
        reading_id = sim_resp.json()["reading"]["reading_id"]

        # 2. Fetch sensor data
        data_resp = requests.get(
            f"{self.base_url}/machine/sensor-data",
            params={"machine_id": "CNC-API-01", "limit": 5},
            timeout=5,
        )
        self.assertEqual(data_resp.status_code, 200)
        self.assertGreaterEqual(data_resp.json()["count"], 1)
        self.assertEqual(data_resp.json()["latest"]["reading_id"], reading_id)

        # 3. Run agents on latest stored reading
        run_resp = requests.post(
            f"{self.base_url}/agents/run",
            json={"machine_id": "CNC-API-01", "reading_id": reading_id},
            timeout=5,
        )
        self.assertEqual(run_resp.status_code, 200)
        run_data = run_resp.json()
        self.assertEqual(run_data["anomaly_report"]["status"], "normal")
        self.assertEqual(run_data["execution"]["status"], "executed")

        # 4. Run critical scenario -> pending_approval -> approve
        crit_resp = requests.post(
            f"{self.base_url}/agents/run",
            json={"machine_id": "CNC-API-01", "scenario": "critical", "seed": 200},
            timeout=5,
        )
        self.assertEqual(crit_resp.status_code, 200)
        crit_data = crit_resp.json()
        action_id = crit_data["decision"]["action_id"]
        self.assertEqual(crit_data["execution"]["status"], "pending_approval")
        self.assertFalse(crit_data["execution"]["executed"])

        approve_resp = requests.post(
            f"{self.base_url}/actions/{action_id}/approve",
            json={"reviewer": "lead_engineer", "note": "Approved shutdown."},
            timeout=5,
        )
        self.assertEqual(approve_resp.status_code, 200)
        self.assertEqual(approve_resp.json()["status"], "approved_and_executed")
        self.assertTrue(approve_resp.json()["executed"])

        # Re-reviewing returns 409 conflict
        conflict_resp = requests.post(
            f"{self.base_url}/actions/{action_id}/reject",
            json={"reviewer": "other"},
            timeout=5,
        )
        self.assertEqual(conflict_resp.status_code, 409)

        # 5. Run second critical scenario -> reject
        crit2_resp = requests.post(
            f"{self.base_url}/agents/run",
            json={"machine_id": "CNC-API-01", "scenario": "critical", "seed": 201},
            timeout=5,
        )
        self.assertEqual(crit2_resp.status_code, 200)
        action_id_2 = crit2_resp.json()["decision"]["action_id"]

        reject_resp = requests.post(
            f"{self.base_url}/actions/{action_id_2}/reject",
            json={"reviewer": "supervisor", "note": "False alarm suspected."},
            timeout=5,
        )
        self.assertEqual(reject_resp.status_code, 200)
        self.assertEqual(reject_resp.json()["status"], "rejected")
        self.assertFalse(reject_resp.json()["executed"])

    def test_error_responses(self) -> None:
        # Unknown action returns 404
        resp = requests.post(
            f"{self.base_url}/actions/act-missing/approve",
            json={"reviewer": "operator"},
            timeout=5,
        )
        self.assertEqual(resp.status_code, 404)

        # Multiple sources returns 400
        resp2 = requests.post(
            f"{self.base_url}/agents/run",
            json={"scenario": "normal", "reading_id": "rdg-123"},
            timeout=5,
        )
        self.assertEqual(resp2.status_code, 400)

        # Unknown machine with no readings returns 404
        resp3 = requests.post(
            f"{self.base_url}/agents/run",
            json={"machine_id": "NON-EXISTENT-99"},
            timeout=5,
        )
        self.assertEqual(resp3.status_code, 404)

        # Reserved / malformed machine_id values return 422
        for bad_id in ("critical", "warning", "normal", "bad id!"):
            with self.subTest(bad_id=bad_id):
                r_sim = requests.post(
                    f"{self.base_url}/machine/simulate",
                    json={"machine_id": bad_id, "scenario": "normal"},
                    timeout=5,
                )
                self.assertEqual(r_sim.status_code, 422)
                r_run = requests.post(
                    f"{self.base_url}/agents/run",
                    json={"machine_id": bad_id, "scenario": "normal"},
                    timeout=5,
                )
                self.assertEqual(r_run.status_code, 422)


if __name__ == "__main__":
    unittest.main()
