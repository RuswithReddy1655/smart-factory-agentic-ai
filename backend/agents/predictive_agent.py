"""Predictive Agent: rule-based equipment failure risk scoring and maintenance guidance."""

from __future__ import annotations

from backend.config import (
    RPM_THRESHOLDS,
    TEMPERATURE_THRESHOLDS,
    VIBRATION_THRESHOLDS,
)
from backend.models import AnomalyReport, RiskAssessment, RiskLevel, SensorReading


def _lerp_clamped(value: float, low: float, high: float, out_low: float, out_high: float) -> float:
    if high == low:
        return out_high
    ratio = max(0.0, min(1.0, (value - low) / (high - low)))
    return out_low + ratio * (out_high - out_low)


class PredictiveAgent:
    """Calculates a transparent rule-based failure risk score (0-100)."""

    def assess(self, reading: SensorReading, anomaly_report: AnomalyReport) -> RiskAssessment:
        """Compute risk score, breakdown, failure window, and recommendations."""
        temp_score = self._score_temperature(reading.temperature)
        vib_score = self._score_vibration(reading.vibration)
        rpm_score = self._score_rpm(reading.rpm)
        compound_score = self._score_compound_anomalies(anomaly_report.anomaly_count)

        total_score = round(min(100.0, temp_score + vib_score + rpm_score + compound_score), 2)
        risk_level = self._classify_risk(total_score)
        failure_window = self._estimate_failure_window(risk_level)
        recommendations = self._build_recommendations(reading, anomaly_report, risk_level)

        breakdown = {
            "temperature": round(temp_score, 2),
            "vibration": round(vib_score, 2),
            "rpm": round(rpm_score, 2),
            "compound_anomalies": round(compound_score, 2),
        }

        summary = (
            f"Failure risk for {reading.machine_id} is {total_score}/100 "
            f"({risk_level.value}). Estimated window: {failure_window}."
        )

        return RiskAssessment(
            reading_id=reading.reading_id,
            report_id=anomaly_report.report_id,
            machine_id=reading.machine_id,
            timestamp=reading.timestamp,
            risk_score=total_score,
            risk_level=risk_level,
            score_breakdown=breakdown,
            estimated_failure_window=failure_window,
            recommendations=recommendations,
            summary=summary,
        )

    @staticmethod
    def _score_temperature(temperature: float) -> float:
        t = TEMPERATURE_THRESHOLDS
        if temperature > t.warning_max:
            return _lerp_clamped(temperature, t.warning_max, 120.0, 32.0, 40.0)
        if temperature > t.normal_max:
            return _lerp_clamped(temperature, t.normal_max, t.warning_max, 16.0, 28.0)
        if temperature < t.warning_min:
            return _lerp_clamped(t.warning_min - temperature, 0.0, 20.0, 32.0, 40.0)
        if temperature < t.normal_min:
            return _lerp_clamped(t.normal_min - temperature, 0.0, 10.0, 16.0, 24.0)
        return _lerp_clamped(temperature, 55.0, t.normal_max, 0.0, 10.0)

    @staticmethod
    def _score_vibration(vibration: float) -> float:
        v = VIBRATION_THRESHOLDS
        if vibration > v.warning_max:
            return _lerp_clamped(vibration, v.warning_max, 12.0, 28.0, 35.0)
        if vibration > v.normal_max:
            return _lerp_clamped(vibration, v.normal_max, v.warning_max, 14.0, 24.0)
        return _lerp_clamped(vibration, v.normal_min, v.normal_max, 0.0, 8.0)

    @staticmethod
    def _score_rpm(rpm: float) -> float:
        r = RPM_THRESHOLDS
        nominal = 1500.0
        if rpm > r.warning_max:
            return _lerp_clamped(rpm, r.warning_max, 2100.0, 15.0, 20.0)
        if rpm < r.warning_min:
            return _lerp_clamped(r.warning_min - rpm, 0.0, 350.0, 15.0, 20.0)
        if rpm > r.normal_max:
            return _lerp_clamped(rpm, r.normal_max, r.warning_max, 7.0, 13.0)
        if rpm < r.normal_min:
            return _lerp_clamped(r.normal_min - rpm, 0.0, 150.0, 7.0, 13.0)
        return _lerp_clamped(abs(rpm - nominal), 0.0, 200.0, 0.0, 4.0)

    @staticmethod
    def _score_compound_anomalies(anomaly_count: int) -> float:
        if anomaly_count >= 3:
            return 10.0
        if anomaly_count == 2:
            return 5.0
        return 0.0

    @staticmethod
    def _classify_risk(score: float) -> RiskLevel:
        if score >= 80.0:
            return RiskLevel.CRITICAL
        if score >= 60.0:
            return RiskLevel.HIGH
        if score >= 30.0:
            return RiskLevel.MEDIUM
        return RiskLevel.LOW

    @staticmethod
    def _estimate_failure_window(risk_level: RiskLevel) -> str:
        windows = {
            RiskLevel.LOW: "No imminent failure (> 7 days)",
            RiskLevel.MEDIUM: "24-72 hours if unaddressed",
            RiskLevel.HIGH: "4-24 hours without intervention",
            RiskLevel.CRITICAL: "< 2 hours (imminent failure risk)",
        }
        return windows[risk_level]

    @staticmethod
    def _build_recommendations(
        reading: SensorReading,
        anomaly_report: AnomalyReport,
        risk_level: RiskLevel,
    ) -> list[str]:
        recommendations: list[str] = []

        metrics = {a.metric for a in anomaly_report.anomalies}
        if "temperature" in metrics:
            if reading.temperature > TEMPERATURE_THRESHOLDS.normal_max:
                recommendations.append(
                    "Inspect coolant flow, thermal paste/heat exchanger, and ventilation."
                )
            else:
                recommendations.append(
                    "Check machine heating element and ambient enclosure temperature."
                )

        if "vibration" in metrics:
            recommendations.append(
                "Inspect spindle bearings, shaft alignment, and mounting bolts."
            )

        if "rpm" in metrics:
            recommendations.append(
                "Verify motor drive controller calibration and belt/gear load."
            )

        if risk_level == RiskLevel.CRITICAL:
            recommendations.append(
                "Initiate controlled emergency shutdown pending operator approval."
            )
        elif risk_level == RiskLevel.HIGH:
            recommendations.append(
                "Reduce operating load by 20% and prioritize urgent maintenance inspection."
            )
        elif risk_level == RiskLevel.MEDIUM:
            recommendations.append(
                "Schedule preventive maintenance during the next planned shift break."
            )
        elif not recommendations:
            recommendations.append(
                "Continue routine telemetry monitoring on standard schedule."
            )

        return recommendations
