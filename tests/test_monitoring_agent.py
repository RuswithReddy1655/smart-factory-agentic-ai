"""Unit tests for MachineSimulator and MonitoringAgent."""

from __future__ import annotations

import unittest

from backend.agents.monitoring_agent import MonitoringAgent
from backend.models import ScenarioType, SensorReading, SeverityLevel
from backend.simulator.machine_simulator import MachineSimulator


class TestMonitoringAgent(unittest.TestCase):
    def setUp(self) -> None:
        self.simulator = MachineSimulator()
        self.agent = MonitoringAgent()

    def test_normal_scenario_has_no_anomalies(self) -> None:
        reading = self.simulator.generate_reading(ScenarioType.NORMAL, seed=42)
        report = self.agent.analyze(reading)

        self.assertEqual(report.status, SeverityLevel.NORMAL)
        self.assertFalse(report.has_anomaly)
        self.assertEqual(report.anomaly_count, 0)
        self.assertEqual(report.anomalies, [])
        self.assertEqual(report.reading_id, reading.reading_id)

    def test_warning_scenario_detects_warning_anomalies(self) -> None:
        reading = self.simulator.generate_reading(ScenarioType.WARNING, seed=42)
        report = self.agent.analyze(reading)

        self.assertEqual(report.status, SeverityLevel.WARNING)
        self.assertTrue(report.has_anomaly)
        self.assertEqual(report.anomaly_count, 3)
        self.assertTrue(all(a.severity == SeverityLevel.WARNING for a in report.anomalies))

    def test_critical_scenario_detects_critical_anomalies(self) -> None:
        reading = self.simulator.generate_reading(ScenarioType.CRITICAL, seed=42)
        report = self.agent.analyze(reading)

        self.assertEqual(report.status, SeverityLevel.CRITICAL)
        self.assertTrue(report.has_anomaly)
        self.assertEqual(report.anomaly_count, 3)
        self.assertTrue(all(a.severity == SeverityLevel.CRITICAL for a in report.anomalies))

    def test_single_low_rpm_critical_anomaly(self) -> None:
        reading = SensorReading(
            machine_id="CNC-02",
            temperature=65.0,
            vibration=1.5,
            rpm=900.0,
        )
        report = self.agent.analyze(reading)

        self.assertEqual(report.status, SeverityLevel.CRITICAL)
        self.assertEqual(report.anomaly_count, 1)
        self.assertEqual(report.anomalies[0].metric, "rpm")
        self.assertEqual(report.anomalies[0].direction, "below")
        self.assertEqual(report.anomalies[0].severity, SeverityLevel.CRITICAL)

    def test_simulator_rejects_invalid_scenario(self) -> None:
        with self.assertRaises(ValueError):
            self.simulator.generate_reading("meltdown")  # type: ignore[arg-type]


if __name__ == "__main__":
    unittest.main()
