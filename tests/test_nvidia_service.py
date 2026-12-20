"""Unit, security, fallback, and safety-invariance tests for NvidiaMaintenanceService."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import httpx2
from openai import (
    APIConnectionError,
    APIStatusError,
    APITimeoutError,
    AuthenticationError,
    RateLimitError,
)

from backend.agents.monitoring_agent import MonitoringAgent
from backend.agents.orchestration_agent import OrchestrationAgent
from backend.agents.predictive_agent import PredictiveAgent
from backend.config import NvidiaConfig
from backend.database import Database
from backend.models import (
    ActionStatus,
    AIInsightStatus,
    DecisionType,
    ScenarioType,
)
from backend.services.nvidia_service import (
    NvidiaMaintenanceService,
    sanitize_error_message,
)
from backend.simulator.machine_simulator import MachineSimulator


def _make_fake_completion(
    content: str | None,
    finish_reason: str = "stop",
    prompt_tokens: int = 120,
    completion_tokens: int = 180,
) -> SimpleNamespace:
    return SimpleNamespace(
        choices=[
            SimpleNamespace(
                message=SimpleNamespace(content=content),
                finish_reason=finish_reason,
            )
        ],
        usage=SimpleNamespace(
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=prompt_tokens + completion_tokens,
        ),
    )


def _make_mock_client(return_value=None, side_effect=None) -> MagicMock:
    client = MagicMock()
    if side_effect is not None:
        client.chat.completions.create.side_effect = side_effect
    else:
        client.chat.completions.create.return_value = return_value
    return client


def _make_http_request() -> httpx2.Request:
    return httpx2.Request("POST", "https://integrate.api.nvidia.com/v1/chat/completions")


def _sample_pipeline_inputs(scenario: ScenarioType = ScenarioType.CRITICAL):
    sim = MachineSimulator()
    reading = sim.generate_reading(scenario, machine_id="CNC-MILL-01", seed=42)
    report = MonitoringAgent().analyze(reading)
    risk = PredictiveAgent().assess(reading, report)
    return reading, report, risk


class TestNvidiaMaintenanceService(unittest.TestCase):
    def setUp(self) -> None:
        self.config = NvidiaConfig(
            api_key="nvapi-test-secret-value-12345",
            base_url="https://integrate.api.nvidia.com/v1",
            model="nvidia/nemotron-3.5-super-vl-120b-a12b",
            enabled=True,
            timeout_seconds=15.0,
            max_tokens=3000,
        )

    def test_config_repr_never_exposes_api_key(self) -> None:
        rendered = repr(self.config)
        self.assertNotIn("nvapi-test-secret-value-12345", rendered)
        self.assertIn("has_api_key=True", rendered)

    def test_sanitize_error_message_redacts_keys_and_bearer_tokens(self) -> None:
        raw = (
            "Failed with key nvapi-test-secret-value-12345 and "
            "other nvapi-ABCDEF_123456 and Authorization: Bearer supersecret.jwt.token"
        )
        cleaned = sanitize_error_message(raw, self.config.api_key)
        self.assertNotIn("nvapi-test-secret-value-12345", cleaned)
        self.assertNotIn("nvapi-ABCDEF_123456", cleaned)
        self.assertNotIn("supersecret.jwt.token", cleaned)
        self.assertIn("[REDACTED]", cleaned)

    def test_valid_json_response_returns_structured_ai_insight(self) -> None:
        reading, report, risk = _sample_pipeline_inputs(ScenarioType.CRITICAL)
        payload = {
            "failure_explanation": "Simultaneous overheating, vibration, and overspeed indicate spindle bearing distress.",
            "likely_causes": [
                "Worn spindle bearings",
                "Inadequate coolant flow",
                "Overspeed drive miscalibration",
            ],
            "preventive_recommendations": [
                "Inspect spindle bearings after approved safe stop",
                "Verify coolant pump pressure and flow",
                "Recalibrate VFD/servo drive RPM limits",
            ],
            "confidence_note": "Advisory only based on single-point telemetry.",
        }
        client = _make_mock_client(return_value=_make_fake_completion(json.dumps(payload)))
        service = NvidiaMaintenanceService(config=self.config, client=client)

        insight = service.generate_insight(reading, report, risk)

        self.assertTrue(insight.available)
        self.assertEqual(insight.source, "nvidia_nemotron")
        self.assertEqual(insight.status, AIInsightStatus.SUCCESS)
        self.assertEqual(insight.model, self.config.model)
        self.assertEqual(len(insight.likely_causes), 3)
        self.assertEqual(len(insight.preventive_recommendations), 3)
        self.assertEqual(insight.token_usage["total_tokens"], 300)
        self.assertIsNotNone(insight.latency_ms)

        call_kwargs = client.chat.completions.create.call_args.kwargs
        self.assertFalse(call_kwargs["stream"])
        self.assertEqual(call_kwargs["max_tokens"], 3000)
        self.assertEqual(
            call_kwargs["extra_body"],
            {"chat_template_kwargs": {"enable_thinking": False}},
        )

    def test_fenced_json_response_is_parsed_cleanly(self) -> None:
        reading, report, risk = _sample_pipeline_inputs(ScenarioType.WARNING)
        wrapped = (
            "Here is the structured assessment:\n```json\n"
            + json.dumps(
                {
                    "failure_explanation": "Elevated temp and vibration suggest early wear.",
                    "likely_causes": ["Mild bearing wear"],
                    "preventive_recommendations": ["Inspect lubrication during shift break"],
                }
            )
            + "\n```"
        )
        service = NvidiaMaintenanceService(
            config=self.config,
            client=_make_mock_client(return_value=_make_fake_completion(wrapped)),
        )
        insight = service.generate_insight(reading, report, risk)
        self.assertTrue(insight.available)
        self.assertEqual(insight.status, AIInsightStatus.SUCCESS)
        self.assertEqual(insight.likely_causes, ["Mild bearing wear"])

    def test_disabled_or_missing_key_returns_fallback_without_api_call(self) -> None:
        reading, report, risk = _sample_pipeline_inputs(ScenarioType.CRITICAL)

        disabled_cfg = NvidiaConfig(api_key="nvapi-unused", enabled=False)
        client_disabled = _make_mock_client()
        res_disabled = NvidiaMaintenanceService(disabled_cfg, client_disabled).generate_insight(
            reading, report, risk
        )
        self.assertFalse(res_disabled.available)
        self.assertEqual(res_disabled.status, AIInsightStatus.DISABLED)
        client_disabled.chat.completions.create.assert_not_called()

        missing_cfg = NvidiaConfig(api_key="", enabled=True)
        res_missing = NvidiaMaintenanceService(missing_cfg).generate_insight(
            reading, report, risk
        )
        self.assertFalse(res_missing.available)
        self.assertEqual(res_missing.status, AIInsightStatus.MISSING_KEY)
        self.assertEqual(res_missing.source, "rule_based_fallback")

    def test_auth_error_rate_limit_timeout_connection_and_status_errors(self) -> None:
        reading, report, risk = _sample_pipeline_inputs(ScenarioType.CRITICAL)
        req = _make_http_request()

        cases = [
            (
                AuthenticationError(
                    "Invalid key nvapi-test-secret-value-12345",
                    response=httpx2.Response(401, request=req),
                    body=None,
                ),
                AIInsightStatus.AUTH_ERROR,
            ),
            (
                RateLimitError(
                    "Rate limit exceeded",
                    response=httpx2.Response(429, request=req),
                    body=None,
                ),
                AIInsightStatus.RATE_LIMITED,
            ),
            (
                APITimeoutError(request=req),
                AIInsightStatus.TIMEOUT,
            ),
            (
                APIConnectionError(request=req),
                AIInsightStatus.CONNECTION_ERROR,
            ),
            (
                APIStatusError(
                    "Service unavailable",
                    response=httpx2.Response(503, request=req),
                    body=None,
                ),
                AIInsightStatus.API_ERROR,
            ),
        ]

        for exc, expected_status in cases:
            with self.subTest(expected=expected_status):
                svc = NvidiaMaintenanceService(
                    config=self.config,
                    client=_make_mock_client(side_effect=exc),
                )
                insight = svc.generate_insight(reading, report, risk)
                self.assertFalse(insight.available)
                self.assertEqual(insight.source, "rule_based_fallback")
                self.assertEqual(insight.status, expected_status)
                self.assertNotIn("nvapi-test-secret-value-12345", insight.error_summary or "")

    def test_empty_or_invalid_json_returns_invalid_response_fallback(self) -> None:
        reading, report, risk = _sample_pipeline_inputs(ScenarioType.CRITICAL)

        for bad_content in ("", "not json at all", json.dumps({"wrong_field": 123})):
            with self.subTest(bad_content=bad_content):
                svc = NvidiaMaintenanceService(
                    config=self.config,
                    client=_make_mock_client(
                        return_value=_make_fake_completion(bad_content, finish_reason="length")
                    ),
                )
                insight = svc.generate_insight(reading, report, risk)
                self.assertFalse(insight.available)
                self.assertEqual(insight.status, AIInsightStatus.INVALID_RESPONSE)

    def test_orchestration_safety_invariants_and_fallback(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "orch_ai.db"
            db = Database(db_path=db_path)
            sim = MachineSimulator()

            # Baseline rule-based run without AI
            reading_base = sim.generate_reading(ScenarioType.CRITICAL, seed=99)
            base_orch = OrchestrationAgent(db=db, nvidia_service=None)
            base_res = base_orch.run_pipeline(reading_base)
            self.assertIsNone(base_res.ai_insight)

            # Run with mocked AI succeeding: score, decision & approval gate MUST match baseline!
            ai_payload = {
                "failure_explanation": "Thermal and vibration overload detected.",
                "likely_causes": ["Bearing damage", "Coolant blockage"],
                "preventive_recommendations": ["Inspect bearings", "Flush coolant loop"],
                "confidence_note": "AI advisory only.",
            }
            ai_svc = NvidiaMaintenanceService(
                config=self.config,
                client=_make_mock_client(return_value=_make_fake_completion(json.dumps(ai_payload))),
            )
            reading_ai = sim.generate_reading(ScenarioType.CRITICAL, seed=99)
            ai_orch = OrchestrationAgent(db=db, nvidia_service=ai_svc)
            ai_res = ai_orch.run_pipeline(reading_ai)

            self.assertEqual(ai_res.risk_assessment.risk_score, base_res.risk_assessment.risk_score)
            self.assertEqual(ai_res.risk_assessment.risk_level, base_res.risk_assessment.risk_level)
            self.assertEqual(ai_res.decision.decision_type, DecisionType.EMERGENCY_SHUTDOWN)
            self.assertTrue(ai_res.decision.requires_approval)
            self.assertEqual(ai_res.execution.status, ActionStatus.PENDING_APPROVAL)
            self.assertFalse(ai_res.execution.executed)
            self.assertIsNotNone(ai_res.ai_insight)
            self.assertTrue(ai_res.ai_insight.available)
            self.assertEqual(ai_res.ai_insight.source, "nvidia_nemotron")

            # Audit log records non-secret AI metadata
            logs = db.get_audit_logs(action_id=ai_res.decision.action_id)
            self.assertEqual(logs[0].details["ai_insight"]["status"], "success")
            self.assertNotIn("nvapi-", json.dumps(logs[0].details))

            # Option A: normal reading skips NVIDIA automatically unless include_ai_insights=True
            mock_norm_client = _make_mock_client(
                return_value=_make_fake_completion(json.dumps(ai_payload))
            )
            norm_orch = OrchestrationAgent(
                db=db,
                nvidia_service=NvidiaMaintenanceService(config=self.config, client=mock_norm_client),
            )
            norm_res = norm_orch.run_pipeline(sim.generate_reading(ScenarioType.NORMAL, seed=1))
            self.assertEqual(norm_res.ai_insight.status, AIInsightStatus.SKIPPED_NORMAL)
            mock_norm_client.chat.completions.create.assert_not_called()

            # Explicit override forces AI call even on normal reading
            forced_res = norm_orch.run_pipeline(
                sim.generate_reading(ScenarioType.NORMAL, seed=2),
                include_ai_insights=True,
            )
            self.assertTrue(forced_res.ai_insight.available)
            mock_norm_client.chat.completions.create.assert_called_once()

            # Failing NVIDIA service MUST NOT break pipeline or safety gating
            failing_svc = NvidiaMaintenanceService(
                config=self.config,
                client=_make_mock_client(side_effect=APITimeoutError(request=_make_http_request())),
            )
            fail_orch = OrchestrationAgent(db=db, nvidia_service=failing_svc)
            fail_res = fail_orch.run_pipeline(sim.generate_reading(ScenarioType.CRITICAL, seed=99))
            self.assertEqual(fail_res.risk_assessment.risk_score, base_res.risk_assessment.risk_score)
            self.assertEqual(fail_res.execution.status, ActionStatus.PENDING_APPROVAL)
            self.assertFalse(fail_res.execution.executed)
            self.assertFalse(fail_res.ai_insight.available)
            self.assertEqual(fail_res.ai_insight.status, AIInsightStatus.TIMEOUT)


if __name__ == "__main__":
    unittest.main()
