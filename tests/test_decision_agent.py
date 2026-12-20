"""Unit tests for DecisionAgent."""

from __future__ import annotations

import unittest

from backend.agents.decision_agent import DecisionAgent
from backend.agents.monitoring_agent import MonitoringAgent
from backend.agents.predictive_agent import PredictiveAgent
from backend.models import ActionPriority, DecisionType, ScenarioType, SensorReading
from backend.simulator.machine_simulator import MachineSimulator


class TestDecisionAgent(unittest.TestCase):
    def setUp(self) -> None:
        self.simulator = MachineSimulator()
        self.monitoring = MonitoringAgent()
        self.predictive = PredictiveAgent()
        self.decision_agent = DecisionAgent()

    def test_normal_decision_continues_monitoring(self) -> None:
        reading = self.simulator.generate_reading(ScenarioType.NORMAL, seed=11)
        report = self.monitoring.analyze(reading)
        risk = self.predictive.assess(reading, report)
        decision = self.decision_agent.decide(report, risk)

        self.assertEqual(decision.decision_type, DecisionType.CONTINUE_MONITORING)
        self.assertEqual(decision.priority, ActionPriority.LOW)
        self.assertFalse(decision.requires_approval)
        self.assertTrue(decision.auto_executable)
        self.assertIn("RULE_NORMAL_OPERATION", decision.matched_rules)

    def test_single_warning_schedules_maintenance_without_approval(self) -> None:
        reading = SensorReading(
            machine_id="CNC-01",
            temperature=85.0,
            vibration=2.0,
            rpm=1500.0,
        )
        report = self.monitoring.analyze(reading)
        risk = self.predictive.assess(reading, report)
        decision = self.decision_agent.decide(report, risk)

        self.assertEqual(decision.decision_type, DecisionType.SCHEDULE_MAINTENANCE)
        self.assertEqual(decision.priority, ActionPriority.MEDIUM)
        self.assertFalse(decision.requires_approval)
        self.assertTrue(decision.auto_executable)
        self.assertIn("RULE_WARNING_TEMPERATURE", decision.matched_rules)

    def test_warning_scenario_throttles_without_critical_approval(self) -> None:
        reading = self.simulator.generate_reading(ScenarioType.WARNING, seed=11)
        report = self.monitoring.analyze(reading)
        risk = self.predictive.assess(reading, report)
        decision = self.decision_agent.decide(report, risk)

        self.assertEqual(decision.decision_type, DecisionType.THROTTLE_AND_INSPECT)
        self.assertEqual(decision.priority, ActionPriority.HIGH)
        self.assertFalse(decision.requires_approval)
        self.assertTrue(decision.auto_executable)
        self.assertIn("RULE_MULTI_WARNING_THROTTLE", decision.matched_rules)

    def test_critical_scenario_requires_human_approval(self) -> None:
        reading = self.simulator.generate_reading(ScenarioType.CRITICAL, seed=11)
        report = self.monitoring.analyze(reading)
        risk = self.predictive.assess(reading, report)
        decision = self.decision_agent.decide(report, risk)

        self.assertEqual(decision.decision_type, DecisionType.EMERGENCY_SHUTDOWN)
        self.assertEqual(decision.priority, ActionPriority.CRITICAL)
        self.assertTrue(decision.requires_approval)
        self.assertFalse(decision.auto_executable)
        self.assertIn("RULE_CRITICAL_TEMPERATURE", decision.matched_rules)
        self.assertIn("RULE_CRITICAL_RISK_SCORE", decision.matched_rules)

    def test_single_critical_sensor_still_requires_approval(self) -> None:
        reading = SensorReading(
            machine_id="CNC-01",
            temperature=104.0,
            vibration=1.2,
            rpm=1500.0,
        )
        report = self.monitoring.analyze(reading)
        risk = self.predictive.assess(reading, report)
        decision = self.decision_agent.decide(report, risk)

        self.assertEqual(decision.decision_type, DecisionType.EMERGENCY_SHUTDOWN)
        self.assertTrue(decision.requires_approval)
        self.assertFalse(decision.auto_executable)
        self.assertIn("RULE_CRITICAL_TEMPERATURE", decision.matched_rules)


if __name__ == "__main__":
    unittest.main()
