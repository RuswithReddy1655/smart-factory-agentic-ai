# Performance & Reliability Report

- **Measurement Policy:** Non-destructive read-only local benchmarks; no excessive load tests and **zero** extra live NVIDIA API quota consumed.

| Test ID | Component | Test Objective | Test Steps | Expected Result | Actual Result | Status | Evidence | Issues Identified | Recommended Fixes |
| :--- | :--- | :--- | :--- | :--- | :--- | :---: | :--- | :--- | :--- |
| `PRF-01` | `GET /health` | Measure local health latency | 5 sequential requests | `< 100 ms` avg | avg **`6.8 ms`** (min `1.2`, max `15.0 ms`) | **PASS** | Live benchmark | None | None |
| `PRF-02` | `GET /machine/sensor-data?limit=5` | Measure SQLite read latency | 5 sequential requests | `< 100 ms` avg | avg **`1.4 ms`** (min `1.2`, max `1.9 ms`) | **PASS** | Live benchmark | None | None |
| `PRF-03` | `GET /ai-insights?limit=5` | Measure indexed AI history read latency | 5 sequential requests | `< 100 ms` avg | avg **`1.3 ms`** (min `1.1`, max `1.7 ms`) | **PASS** | Live benchmark | None | None |
| `PRF-04` | `GET /ai-insights/ai-nonexistent` | Measure 404 lookup latency | 5 sequential requests | `< 100 ms` avg | avg **`1.0 ms`** (min `0.9`, max `1.3 ms`) | **PASS** | Live benchmark | None | None |
| `PRF-05` | Concurrent Reads | Check SQLite read concurrency | 12 concurrent GETs across 6 worker threads | All HTTP `200`, low latency | 12/12 `200` in **`32.3 ms`** total | **PASS** | Live probe | None | Enable WAL mode only if high write concurrency is needed later |
| `PRF-06` | NVIDIA Inference Latency | Record actual Nemotron latency from DB | Read `ai_insights.latency_ms` (`ai-4540e5a68498`) | Within `30s` timeout | **`3339.6 ms`** (`909` total tokens) | **PASS** | SQLite `ai_insights` | External API latency dominates pipeline when triggered | Already mitigated by skipping `normal` readings automatically |
| `PRF-07` | Full Unit Test Runtime | Verify fast CI feedback | `.venv/bin/python -m unittest discover -s tests -v` | Fast offline execution | **`54` tests in `1.567s`** | **PASS** | CLI output | None | None |
| `PRF-08` | Error Recovery | Confirm backend stays usable after NVIDIA timeout | Run `test_nvidia_failure_does_not_interrupt_orchestration` | Returns rule-based result + fallback `ai_insight` | Verified | **PASS** | `test_ai_insights.py` | None | None |
| `PRF-09` | Heavy Load / Restart Chaos | Full soak/stress test & container restart recovery | Not executed (avoid mutating live services/DB) | N/A | Skipped intentionally | **NOT TESTED** | Out of scope for non-destructive audit | Not measured | Run on staging environment if deploying multi-user |
