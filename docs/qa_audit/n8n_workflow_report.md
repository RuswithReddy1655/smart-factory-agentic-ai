# n8n Workflow Audit Report (Updated After Website Integration)

- **Runtime:** Docker container `n8n` (`docker.n8n.io/n8nio/n8n:latest`)
- **Binding:** `127.0.0.1:5678->5678/tcp` (localhost-only)
- **FastAPI Proxy:** `backend/services/n8n_service.py` (`POST /workflow/trigger`, `GET /workflow/status`)
- **Important:** Webhook URLs and optional auth tokens are never exposed in reports, API responses, logs, SQLite, or frontend code.

| Test ID | Component | Test Objective | Test Steps | Expected Result | Actual Result | Status | Evidence | Issues Identified | Recommended Fixes |
| :--- | :--- | :--- | :--- | :--- | :--- | :---: | :--- | :--- | :--- |
| `N8N-01` | Container & Health | Confirm Docker `n8n` container healthy | `docker ps` + `GET /healthz` | `Up`, HTTP `200 ok` | `Up`, `200 {"status":"ok"}` | **PASS** | Live probe | None | None |
| `N8N-02` | Integration Service | Verify config redaction, availability/offline/unconfigured status | `tests/test_n8n_service.py` | No URL/token leaks; accurate status | Passed | **PASS** | Unit tests | None | None |
| `N8N-03` | Scenarios (Mocked E2E) | Verify normal, warning, critical, 404, 500, timeout, async ack | `tests/test_n8n_service.py` | Clear statuses (`completed`, `pending_approval`, `submitted`, `failed`) | All passed | **PASS** | 8 new tests in `test_n8n_service.py` | None | None |
| `N8N-04` | Validation & Dedup | Block invalid scenario/machine_id (`422`) and rapid duplicate (`409`) | FastAPI endpoint tests | `422` and `409` returned | Verified | **PASS** | `TestN8nWorkflowAPIAndDashboard` | None | None |
| `N8N-05` | Approval / Rejection Sync | Verify `get_status()` updates after SQLite approve/reject | `test_status_syncs_after_human_approval_and_rejection_in_sqlite` | Transitions to `completed` / `rejected` | Verified | **PASS** | `test_n8n_service.py` | None | None |
| `N8N-06` | Dashboard Panel | Render n8n control panel on Agent Intelligence page | `AppTest` with live test server | Shows status & badges without leaking URL | Verified | **PASS** | `test_dashboard_agent_intelligence_renders_n8n_panel` | None | None |
| `N8N-07` | Live Production Webhook | Trigger real `POST /webhook/smart-factory` end-to-end | Requires `N8N_WEBHOOK_URL` in `.env` and Active workflow | Real n8n execution completes | `N8N_WEBHOOK_URL` not yet added to user `.env` | **NOT TESTED** | Live `GET /workflow/status` reports `not_configured` | User must set `N8N_WEBHOOK_URL` & activate workflow | Set `.env` var, restart FastAPI, trigger test scenario |
| `N8N-08` | Workflow JSON Export | Audit node graph from `n8n/` | Check `n8n/` directory | Exported JSON present | Folder empty | **NOT TESTED** | Directory scan | Not exported from Docker volume | Export sanitized JSON into `n8n/` |
