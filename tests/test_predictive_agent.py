"""Unit tests for PredictiveAgent."""

from __future__ import annotations

import unittest

from backend.agents.monitoring_agent import MonitoringAgent
from backend.agents.predictive_agent import PredictiveAgent
from backend.models import RiskLevel, ScenarioType, SensorReading
from backend.simulator.machine_simulator import MachineSimulator


class TestPredictiveAgent(unittest.TestCase):
    def setUp(self) -> None:
        self.simulator = MachineSimulator()
        self.monitoring = MonitoringAgent()
        self.predictive = PredictiveAgent()

    def test_normal_scenario_is_low_risk(self) -> None:
        reading = self.simulator.generate_reading(ScenarioType.NORMAL, seed=7)
        report = self.monitoring.analyze(reading)
        assessment = self.predictive.assess(reading, report)

        self.assertEqual(assessment.risk_level, RiskLevel.LOW)
        self.assertLess(assessment.risk_score, 30.0)
        self.assertEqual(assessment.score_breakdown["compound_anomalies"], 0.0)
        self.assertIn("temperature", assessment.score_breakdown)
        self.assertGreaterEqual(len(assessment.recommendations), 1)

    def test_warning_scenario_is_elevated_risk(self) -> None:
        reading = self.simulator.generate_reading(ScenarioType.WARNING, seed=7)
        report = self.monitoring.analyze(reading)
        assessment = self.predictive.assess(reading, report)

        self.assertIn(assessment.risk_level, (RiskLevel.MEDIUM, RiskLevel.HIGH))
        self.assertGreaterEqual(assessment.risk_score, 30.0)
        self.assertLess(assessment.risk_score, 80.0)
        self.assertEqual(assessment.score_breakdown["compound_anomalies"], 10.0)

    def test_critical_scenario_is_critical_risk(self) -> None:
        reading = self.simulator.generate_reading(ScenarioType.CRITICAL, seed=7)
        report = self.monitoring.analyze(reading)
        assessment = self.predictive.assess(reading, report)

        self.assertEqual(assessment.risk_level, RiskLevel.CRITICAL)
        self.assertGreaterEqual(assessment.risk_score, 80.0)
        self.assertLessEqual(assessment.risk_score, 100.0)
        self.assertIn("< 2 hours", assessment.estimated_failure_window)

    def test_extreme_values_cap_risk_score_at_100(self) -> None:
        reading = SensorReading(
            machine_id="CNC-99",
            temperature=250.0,
            vibration=40.0,
            rpm=5000.0,
        )
        report = self.monitoring.analyze(reading)
        assessment = self.predictive.assess(reading, report)

        self.assertEqual(assessment.risk_score, 100.0)
        self.assertEqual(assessment.risk_level, RiskLevel.CRITICAL)

    def test_score_breakdown_matches_total_when_below_cap(self) -> None:
        reading = SensorReading(
            machine_id="CNC-03",
            temperature=66.0,
            vibration=1.8,
            rpm=1500.0,
        )
        report = self.monitoring.analyze(reading)
        assessment = self.predictive.assess(reading, report)

        expected = round(sum(assessment.score_breakdown.values()), 2)
        self.assertEqual(assessment.risk_score, expected)


if __name__ == "__main__":
    unittest.main()
