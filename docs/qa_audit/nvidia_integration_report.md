# NVIDIA Nemotron Integration Audit Report

- **Endpoint:** `https://integrate.api.nvidia.com/v1`
- **Model:** `nvidia/nemotron-3.5-super-vl-120b-a12b`
- **Module:** `backend/services/nvidia_service.py`
- **Quota Policy:** Live API calls were **not** repeated unnecessarily during this audit; existing persisted live insight `ai-4540e5a68498` plus mocked unit tests were used.

| Test ID | Component | Test Objective | Test Steps | Expected Result | Actual Result | Status | Evidence | Issues Identified | Recommended Fixes |
| :--- | :--- | :--- | :--- | :--- | :--- | :---: | :--- | :--- | :--- |
| `NV-01` | Credential Format | Confirm `.env` contains valid key format without printing value | Inspect prefix & length via Python | Starts with `nvapi-`, non-empty | Starts with `nvapi-`, length `70` (value never printed) | **PASS** | Safe env check | None | None |
| `NV-02` | Live Connectivity | Confirm real Nemotron API returns validated structured JSON | Inspect persisted live DB insight `ai-4540e5a68498` (from `2026-12-20T05:44:27Z`) | `status=success`, `available=1`, tokens & latency stored | `status=success`, `available=1`, `latency_ms=3339.6`, `total_tokens=909` | **PASS** | SQLite `ai_insights` + `GET /ai-insights` | None | None |
| `NV-03` | Normal Scenario Gating | Conserve quota on normal telemetry | Run `OrchestrationAgent` with `scenario=normal` (default `include_ai_insights=None`) | Skips API call, returns `skipped_normal` | Verified zero SDK calls & `SKIPPED_NORMAL` | **PASS** | `test_nvidia_service.py` | None | None |
| `NV-04` | Warning/Critical Enrichment | Enrich anomalies automatically + support `include_ai_insights=True/False` | Run mocked pipeline tests | Auto-runs on warning/critical; override respected | Verified both default & explicit overrides | **PASS** | `test_nvidia_service.py`, `test_ai_insights.py` | None | None |
| `NV-05` | Error Handling & Fallback | Handle `401`, `429`, timeout, connection, `503`, empty, invalid JSON | Run mocked exception suite (`httpx2`) | Graceful `rule_based_fallback`; backend pipeline never fails | All 8 error/invalid cases return sanitized fallback | **PASS** | `test_nvidia_service.py` | None | None |
| `NV-06` | Secret Redaction | Ensure API keys & Bearer tokens never appear in repr, logs, or DB | Test `repr(config)`, `sanitize_error_message()`, DB insert | Redacted to `[REDACTED]` / `[REDACTED_NVIDIA_KEY]` | Confirmed zero leaks in logs & DB (`0` hits) | **PASS** | Unit tests + DB secret scan | None | None |
| `NV-07` | Safety Authority | Verify AI cannot alter `risk_score` or bypass human approval | Compare baseline vs mocked AI success/failure | Exact same score, decision, and `pending_approval` | Confirmed invariant | **PASS** | `test_nvidia_service.py`, `test_ai_insights.py` | None | None |
| `NV-08` | Planned NVIDIA Stack | Check whether Omniverse / Isaac Sim / NeMo Guardrails are integrated | Scan codebase & dependencies | Accurate status reporting | Not implemented (clearly marked Planned in README & UI) | **PASS** *(documented)* | Codebase scan | Planned future milestones only | Implement in future phases |
