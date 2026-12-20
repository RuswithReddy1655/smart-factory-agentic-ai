"""Unit and persistence tests for OrchestrationAgent."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from backend.agents.orchestration_agent import (
    ActionNotFoundError,
    InvalidActionStateError,
    OrchestrationAgent,
)
from backend.database import Database
from backend.models import ActionStatus, DecisionType, ScenarioType
from backend.simulator.machine_simulator import MachineSimulator


class TestOrchestrationAgent(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmpdir.name) / "test_factory.db"
        self.db = Database(db_path=self.db_path)
        self.simulator = MachineSimulator()
        self.orchestrator = OrchestrationAgent(db=self.db)

    def tearDown(self) -> None:
        self._tmpdir.cleanup()

    def test_normal_scenario_executes_automatically_and_persists(self) -> None:
        reading = self.simulator.generate_reading(ScenarioType.NORMAL, seed=1)
        result = self.orchestrator.run_pipeline(reading)

        self.assertEqual(result.decision.decision_type, DecisionType.CONTINUE_MONITORING)
        self.assertFalse(result.execution.requires_approval)
        self.assertEqual(result.execution.status, ActionStatus.EXECUTED)
        self.assertTrue(result.execution.executed)

        self.assertIsNotNone(self.db.get_sensor_reading(reading.reading_id))
        self.assertIsNotNone(self.db.get_anomaly_report(result.anomaly_report.report_id))
        self.assertIsNotNone(self.db.get_risk_assessment(result.risk_assessment.assessment_id))
        self.assertIsNotNone(self.db.get_decision(result.decision.action_id))
        self.assertIsNotNone(self.db.get_execution_by_action_id(result.decision.action_id))

    def test_warning_scenario_executes_safe_action_automatically(self) -> None:
        reading = self.simulator.generate_reading(ScenarioType.WARNING, seed=2)
        result = self.orchestrator.run_pipeline(reading)

        self.assertEqual(result.decision.decision_type, DecisionType.THROTTLE_AND_INSPECT)
        self.assertFalse(result.execution.requires_approval)
        self.assertEqual(result.execution.status, ActionStatus.EXECUTED)
        self.assertTrue(result.execution.executed)

    def test_critical_scenario_never_auto_executes(self) -> None:
        reading = self.simulator.generate_reading(ScenarioType.CRITICAL, seed=3)
        result = self.orchestrator.run_pipeline(reading)

        self.assertEqual(result.decision.decision_type, DecisionType.EMERGENCY_SHUTDOWN)
        self.assertTrue(result.execution.requires_approval)
        self.assertEqual(result.execution.status, ActionStatus.PENDING_APPROVAL)
        self.assertFalse(result.execution.executed)
        self.assertIsNone(result.execution.executed_at)

    def test_human_approval_executes_pending_critical_action(self) -> None:
        reading = self.simulator.generate_reading(ScenarioType.CRITICAL, seed=4)
        result = self.orchestrator.run_pipeline(reading)
        action_id = result.decision.action_id

        approved = self.orchestrator.approve_action(
            action_id=action_id,
            reviewer="shift_lead",
            note="Verified overheating via thermal camera.",
        )

        self.assertEqual(approved.status, ActionStatus.APPROVED_AND_EXECUTED)
        self.assertTrue(approved.executed)
        self.assertEqual(approved.reviewed_by, "shift_lead")
        self.assertIsNotNone(approved.reviewed_at)
        self.assertIsNotNone(approved.executed_at)

        stored = self.db.get_execution_by_action_id(action_id)
        self.assertIsNotNone(stored)
        self.assertEqual(stored.status, ActionStatus.APPROVED_AND_EXECUTED)

        logs = self.db.get_audit_logs(action_id=action_id)
        event_types = [log.event_type for log in logs]
        self.assertEqual(event_types, ["orchestration_run", "action_approved"])

    def test_human_rejection_blocks_execution(self) -> None:
        reading = self.simulator.generate_reading(ScenarioType.CRITICAL, seed=5)
        result = self.orchestrator.run_pipeline(reading)
        action_id = result.decision.action_id

        rejected = self.orchestrator.reject_action(
            action_id=action_id,
            reviewer="plant_manager",
            note="Sensor calibration check required first.",
        )

        self.assertEqual(rejected.status, ActionStatus.REJECTED)
        self.assertFalse(rejected.executed)
        self.assertEqual(rejected.reviewed_by, "plant_manager")
        self.assertIsNotNone(rejected.reviewed_at)
        self.assertIsNone(rejected.executed_at)

        logs = self.db.get_audit_logs(action_id=action_id)
        event_types = [log.event_type for log in logs]
        self.assertEqual(event_types, ["orchestration_run", "action_rejected"])

    def test_double_review_raises_invalid_state_error(self) -> None:
        reading = self.simulator.generate_reading(ScenarioType.CRITICAL, seed=6)
        result = self.orchestrator.run_pipeline(reading)
        action_id = result.decision.action_id

        self.orchestrator.approve_action(action_id=action_id, reviewer="lead")
        with self.assertRaises(InvalidActionStateError):
            self.orchestrator.reject_action(action_id=action_id, reviewer="other")

    def test_unknown_action_id_raises_not_found(self) -> None:
        with self.assertRaises(ActionNotFoundError):
            self.orchestrator.approve_action("act-doesnotexist")
        with self.assertRaises(ActionNotFoundError):
            self.orchestrator.reject_action("act-doesnotexist")


if __name__ == "__main__":
    unittest.main()
