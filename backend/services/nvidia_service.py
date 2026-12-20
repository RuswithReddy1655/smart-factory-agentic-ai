"""Advisory NVIDIA Nemotron service for Smart Factory failure explanations.

Safety guarantees:
- Never modifies deterministic risk scores or severity classifications.
- Never issues or executes machine commands.
- Never exposes API keys in logs, exceptions, or API payloads.
- Always degrades gracefully to a structured fallback AIInsight on any failure.
"""

from __future__ import annotations

import json
import logging
import re
import time
from typing import Any

from openai import (
    APIConnectionError,
    APIError,
    APIStatusError,
    APITimeoutError,
    AuthenticationError,
    OpenAI,
    RateLimitError,
)
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from backend.config import (
    RPM_THRESHOLDS,
    TEMPERATURE_THRESHOLDS,
    VIBRATION_THRESHOLDS,
    NvidiaConfig,
    load_nvidia_config,
)
from backend.models import (
    AIInsight,
    AIInsightStatus,
    AnomalyReport,
    RiskAssessment,
    SensorReading,
)

logger = logging.getLogger(__name__)


class _ParsedNvidiaPayload(BaseModel):
    """Strict schema expected from NVIDIA Nemotron JSON output."""

    model_config = ConfigDict(extra="ignore")

    failure_explanation: str = Field(min_length=1, max_length=2000)
    likely_causes: list[str] = Field(min_length=1, max_length=8)
    preventive_recommendations: list[str] = Field(min_length=1, max_length=8)
    confidence_note: str = Field(
        default="AI advisory guidance based on single-point telemetry; verify physically before maintenance.",
        max_length=500,
    )


def sanitize_error_message(message: str, api_key: str = "") -> str:
    """Redact NVIDIA credentials and Bearer tokens from any error text."""
    sanitized = str(message)
    if api_key:
        sanitized = sanitized.replace(api_key, "[REDACTED]")
    sanitized = re.sub(r"nvapi-[A-Za-z0-9_-]+", "[REDACTED_NVIDIA_KEY]", sanitized)
    sanitized = re.sub(
        r"(Bearer\s+)[A-Za-z0-9._~+/=-]+",
        r"\1[REDACTED]",
        sanitized,
        flags=re.IGNORECASE,
    )
    return sanitized


def _extract_json_object(raw_text: str) -> str:
    """Strip optional markdown code fences and isolate the top-level JSON object."""
    text = raw_text.strip()
    fence_match = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, flags=re.DOTALL | re.IGNORECASE)
    if fence_match:
        return fence_match.group(1)

    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end != -1 and end > start:
        return text[start : end + 1]
    return text


class NvidiaMaintenanceService:
    """Calls NVIDIA Nemotron (OpenAI-compatible API) for advisory failure insights."""

    def __init__(
        self,
        config: NvidiaConfig | None = None,
        client: Any | None = None,
    ) -> None:
        self.config = config or load_nvidia_config()
        self._client = client

    def _get_client(self) -> Any:
        if self._client is not None:
            return self._client
        return OpenAI(
            base_url=self.config.base_url,
            api_key=self.config.api_key,
            timeout=self.config.timeout_seconds,
        )

    def _build_messages(
        self,
        reading: SensorReading,
        anomaly_report: AnomalyReport,
        risk_assessment: RiskAssessment,
    ) -> list[dict[str, str]]:
        """Build a structured industrial maintenance prompt without sensitive metadata."""
        telemetry_context = {
            "machine_id": reading.machine_id,
            "telemetry": {
                "temperature_c": reading.temperature,
                "vibration_mm_s": reading.vibration,
                "rpm": reading.rpm,
            },
            "operating_thresholds": {
                "temperature_c": {
                    "normal": [TEMPERATURE_THRESHOLDS.normal_min, TEMPERATURE_THRESHOLDS.normal_max],
                    "warning_max": TEMPERATURE_THRESHOLDS.warning_max,
                },
                "vibration_mm_s": {
                    "normal": [VIBRATION_THRESHOLDS.normal_min, VIBRATION_THRESHOLDS.normal_max],
                    "warning_max": VIBRATION_THRESHOLDS.warning_max,
                },
                "rpm": {
                    "normal": [RPM_THRESHOLDS.normal_min, RPM_THRESHOLDS.normal_max],
                    "warning": [RPM_THRESHOLDS.warning_min, RPM_THRESHOLDS.warning_max],
                },
            },
            "monitoring_status": anomaly_report.status.value,
            "anomalies": [
                {
                    "metric": a.metric,
                    "value": a.value,
                    "threshold": a.threshold,
                    "direction": a.direction,
                    "severity": a.severity.value,
                }
                for a in anomaly_report.anomalies
            ],
            "official_rule_based_risk": {
                "risk_score": risk_assessment.risk_score,
                "risk_level": risk_assessment.risk_level.value,
                "score_breakdown": risk_assessment.score_breakdown,
                "estimated_failure_window": risk_assessment.estimated_failure_window,
            },
        }

        system_prompt = (
            "You are an industrial CNC maintenance advisor supporting a smart factory control room. "
            "Your role is STRICTLY ADVISORY: do not alter or question the official rule-based risk score, "
            "and never instruct autonomous execution of emergency shutdowns. "
            "Respond with ONLY a single valid JSON object (no prose outside JSON) using exactly these keys:\n"
            "{\n"
            '  "failure_explanation": "Concise explanation tying the readings to likely degradation mechanisms.",\n'
            '  "likely_causes": ["Cause 1", "Cause 2", "Cause 3"],\n'
            '  "preventive_recommendations": ["Action 1", "Action 2", "Action 3"],\n'
            '  "confidence_note": "Brief caveat noting this is AI advisory guidance from single-point telemetry."\n'
            "}"
        )
        user_prompt = (
            "Analyze this validated machine telemetry and official risk assessment:\n"
            f"{json.dumps(telemetry_context, indent=2)}"
        )
        return [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ]

    def _fallback(
        self,
        status: AIInsightStatus,
        error_summary: str | None = None,
        latency_ms: float | None = None,
        token_usage: dict[str, int] | None = None,
    ) -> AIInsight:
        return AIInsight(
            source="rule_based_fallback",
            status=status,
            model=self.config.model,
            available=False,
            failure_explanation="",
            likely_causes=[],
            preventive_recommendations=[],
            confidence_note="Rule-based deterministic assessment remains authoritative.",
            latency_ms=latency_ms,
            token_usage=token_usage,
            error_summary=error_summary,
        )

    def generate_insight(
        self,
        reading: SensorReading,
        anomaly_report: AnomalyReport,
        risk_assessment: RiskAssessment,
    ) -> AIInsight:
        """Generate structured AI maintenance insight with full error isolation."""
        if not self.config.enabled:
            return self._fallback(
                AIInsightStatus.DISABLED,
                error_summary="NVIDIA AI enrichment is disabled via configuration.",
            )

        if not self.config.has_api_key and self._client is None:
            return self._fallback(
                AIInsightStatus.MISSING_KEY,
                error_summary="NVIDIA_API_KEY is not configured.",
            )

        messages = self._build_messages(reading, anomaly_report, risk_assessment)
        started = time.perf_counter()

        try:
            client = self._get_client()
            completion = client.chat.completions.create(
                model=self.config.model,
                messages=messages,
                temperature=self.config.temperature,
                max_tokens=self.config.max_tokens,
                stream=False,
                extra_body={"chat_template_kwargs": {"enable_thinking": False}},
            )
        except AuthenticationError as exc:
            status_code = getattr(exc, "status_code", 401)
            msg = sanitize_error_message(getattr(exc, "message", str(exc)), self.config.api_key)
            logger.warning("NVIDIA auth failure (HTTP %s): %s", status_code, msg)
            return self._fallback(
                AIInsightStatus.AUTH_ERROR,
                error_summary=f"HTTP {status_code}: {msg}",
                latency_ms=round((time.perf_counter() - started) * 1000.0, 1),
            )
        except RateLimitError as exc:
            status_code = getattr(exc, "status_code", 429)
            msg = sanitize_error_message(getattr(exc, "message", str(exc)), self.config.api_key)
            logger.warning("NVIDIA rate limit (HTTP %s): %s", status_code, msg)
            return self._fallback(
                AIInsightStatus.RATE_LIMITED,
                error_summary=f"HTTP {status_code}: {msg}",
                latency_ms=round((time.perf_counter() - started) * 1000.0, 1),
            )
        except APITimeoutError as exc:
            msg = sanitize_error_message(str(exc), self.config.api_key)
            logger.warning("NVIDIA request timeout: %s", msg)
            return self._fallback(
                AIInsightStatus.TIMEOUT,
                error_summary=f"Request timed out: {msg}",
                latency_ms=round((time.perf_counter() - started) * 1000.0, 1),
            )
        except APIConnectionError as exc:
            msg = sanitize_error_message(str(exc), self.config.api_key)
            logger.warning("NVIDIA connection error: %s", msg)
            return self._fallback(
                AIInsightStatus.CONNECTION_ERROR,
                error_summary=msg,
                latency_ms=round((time.perf_counter() - started) * 1000.0, 1),
            )
        except APIStatusError as exc:
            msg = sanitize_error_message(getattr(exc, "message", str(exc)), self.config.api_key)
            logger.warning("NVIDIA API status error (HTTP %s): %s", exc.status_code, msg)
            return self._fallback(
                AIInsightStatus.API_ERROR,
                error_summary=f"HTTP {exc.status_code}: {msg}",
                latency_ms=round((time.perf_counter() - started) * 1000.0, 1),
            )
        except APIError as exc:
            msg = sanitize_error_message(str(exc), self.config.api_key)
            logger.warning("NVIDIA API error: %s", msg)
            return self._fallback(
                AIInsightStatus.API_ERROR,
                error_summary=msg,
                latency_ms=round((time.perf_counter() - started) * 1000.0, 1),
            )
        except Exception as exc:
            msg = sanitize_error_message(str(exc), self.config.api_key)
            logger.warning("Unexpected NVIDIA service error (%s): %s", type(exc).__name__, msg)
            return self._fallback(
                AIInsightStatus.API_ERROR,
                error_summary=f"{type(exc).__name__}: {msg}",
                latency_ms=round((time.perf_counter() - started) * 1000.0, 1),
            )

        latency_ms = round((time.perf_counter() - started) * 1000.0, 1)
        token_usage = None
        usage = getattr(completion, "usage", None)
        if usage is not None:
            token_usage = {
                "prompt_tokens": int(getattr(usage, "prompt_tokens", 0) or 0),
                "completion_tokens": int(getattr(usage, "completion_tokens", 0) or 0),
                "total_tokens": int(getattr(usage, "total_tokens", 0) or 0),
            }

        choices = getattr(completion, "choices", None) or []
        if not choices:
            return self._fallback(
                AIInsightStatus.INVALID_RESPONSE,
                error_summary="NVIDIA API returned no completion choices.",
                latency_ms=latency_ms,
                token_usage=token_usage,
            )

        raw_content = (getattr(choices[0].message, "content", None) or "").strip()
        if not raw_content:
            finish_reason = getattr(choices[0], "finish_reason", "unknown")
            return self._fallback(
                AIInsightStatus.INVALID_RESPONSE,
                error_summary=f"NVIDIA API returned empty message.content (finish_reason={finish_reason}).",
                latency_ms=latency_ms,
                token_usage=token_usage,
            )

        json_text = _extract_json_object(raw_content)
        try:
            parsed_dict = json.loads(json_text)
            validated = _ParsedNvidiaPayload.model_validate(parsed_dict)
        except (json.JSONDecodeError, ValidationError) as exc:
            logger.warning("NVIDIA response failed structured validation: %s", type(exc).__name__)
            return self._fallback(
                AIInsightStatus.INVALID_RESPONSE,
                error_summary=f"Invalid structured JSON from NVIDIA model: {type(exc).__name__}.",
                latency_ms=latency_ms,
                token_usage=token_usage,
            )

        return AIInsight(
            source="nvidia_nemotron",
            status=AIInsightStatus.SUCCESS,
            model=self.config.model,
            available=True,
            failure_explanation=validated.failure_explanation.strip(),
            likely_causes=[item.strip() for item in validated.likely_causes if item.strip()],
            preventive_recommendations=[
                item.strip() for item in validated.preventive_recommendations if item.strip()
            ],
            confidence_note=validated.confidence_note.strip(),
            latency_ms=latency_ms,
            token_usage=token_usage,
            error_summary=None,
        )
