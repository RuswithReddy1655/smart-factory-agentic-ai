"""Monitoring Agent: detects abnormal machine sensor readings."""

from __future__ import annotations

from backend.config import (
    RPM_THRESHOLDS,
    TEMPERATURE_THRESHOLDS,
    VIBRATION_THRESHOLDS,
    MetricThresholds,
)
from backend.models import AnomalyReport, SensorAnomaly, SensorReading, SeverityLevel

_SEVERITY_RANK = {
    SeverityLevel.NORMAL: 0,
    SeverityLevel.WARNING: 1,
    SeverityLevel.CRITICAL: 2,
}


class MonitoringAgent:
    """Evaluates telemetry against operating thresholds to produce anomaly reports."""

    def __init__(
        self,
        temperature_thresholds: MetricThresholds = TEMPERATURE_THRESHOLDS,
        vibration_thresholds: MetricThresholds = VIBRATION_THRESHOLDS,
        rpm_thresholds: MetricThresholds = RPM_THRESHOLDS,
    ) -> None:
        self.temperature_thresholds = temperature_thresholds
        self.vibration_thresholds = vibration_thresholds
        self.rpm_thresholds = rpm_thresholds

    def analyze(self, reading: SensorReading) -> AnomalyReport:
        """Inspect a sensor reading and return a structured AnomalyReport."""
        anomalies: list[SensorAnomaly] = []

        temp_anomaly = self._check_metric(reading.temperature, self.temperature_thresholds)
        if temp_anomaly:
            anomalies.append(temp_anomaly)

        vib_anomaly = self._check_metric(reading.vibration, self.vibration_thresholds)
        if vib_anomaly:
            anomalies.append(vib_anomaly)

        rpm_anomaly = self._check_metric(reading.rpm, self.rpm_thresholds)
        if rpm_anomaly:
            anomalies.append(rpm_anomaly)

        overall_status = SeverityLevel.NORMAL
        for anomaly in anomalies:
            if _SEVERITY_RANK[anomaly.severity] > _SEVERITY_RANK[overall_status]:
                overall_status = anomaly.severity

        has_anomaly = len(anomalies) > 0
        if not has_anomaly:
            summary = (
                f"Machine {reading.machine_id} is operating normally "
                f"(temp={reading.temperature}°C, vibration={reading.vibration} mm/s, "
                f"rpm={reading.rpm})."
            )
        else:
            metrics = ", ".join(f"{a.metric} ({a.severity.value})" for a in anomalies)
            summary = (
                f"Detected {len(anomalies)} anomaly(ies) on {reading.machine_id} "
                f"with overall status '{overall_status.value}': {metrics}."
            )

        return AnomalyReport(
            reading_id=reading.reading_id,
            machine_id=reading.machine_id,
            timestamp=reading.timestamp,
            status=overall_status,
            has_anomaly=has_anomaly,
            anomaly_count=len(anomalies),
            anomalies=anomalies,
            summary=summary,
        )

    @staticmethod
    def _check_metric(value: float, thresholds: MetricThresholds) -> SensorAnomaly | None:
        if value > thresholds.warning_max:
            return SensorAnomaly(
                metric=thresholds.metric,
                value=value,
                threshold=thresholds.warning_max,
                unit=thresholds.unit,
                direction="above",
                deviation=round(value - thresholds.warning_max, 2),
                severity=SeverityLevel.CRITICAL,
                message=(
                    f"{thresholds.metric.capitalize()} {value} {thresholds.unit} exceeds "
                    f"critical upper limit of {thresholds.warning_max} {thresholds.unit}."
                ),
            )

        if value < thresholds.warning_min:
            return SensorAnomaly(
                metric=thresholds.metric,
                value=value,
                threshold=thresholds.warning_min,
                unit=thresholds.unit,
                direction="below",
                deviation=round(thresholds.warning_min - value, 2),
                severity=SeverityLevel.CRITICAL,
                message=(
                    f"{thresholds.metric.capitalize()} {value} {thresholds.unit} is below "
                    f"critical lower limit of {thresholds.warning_min} {thresholds.unit}."
                ),
            )

        if value > thresholds.normal_max:
            return SensorAnomaly(
                metric=thresholds.metric,
                value=value,
                threshold=thresholds.normal_max,
                unit=thresholds.unit,
                direction="above",
                deviation=round(value - thresholds.normal_max, 2),
                severity=SeverityLevel.WARNING,
                message=(
                    f"{thresholds.metric.capitalize()} {value} {thresholds.unit} exceeds "
                    f"normal upper limit of {thresholds.normal_max} {thresholds.unit}."
                ),
            )

        if value < thresholds.normal_min:
            return SensorAnomaly(
                metric=thresholds.metric,
                value=value,
                threshold=thresholds.normal_min,
                unit=thresholds.unit,
                direction="below",
                deviation=round(thresholds.normal_min - value, 2),
                severity=SeverityLevel.WARNING,
                message=(
                    f"{thresholds.metric.capitalize()} {value} {thresholds.unit} is below "
                    f"normal lower limit of {thresholds.normal_min} {thresholds.unit}."
                ),
            )

        return None
