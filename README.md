# Smart Factory Agentic AI

An industrial SCADA monitoring and multi-agent predictive maintenance platform powered by **FastAPI**, **SQLite**, **Streamlit**, **Plotly**, **n8n Community Edition**, and **NVIDIA Nemotron** (strictly advisory).

> **Safety Notice:** All machine executions are simulated. No real industrial hardware is controlled. AI-generated recommendations are advisory only and do not directly control machine execution. Critical actions always require explicit human approval.

---

## Architecture

1. **Monitoring Agent** (`backend/agents/monitoring_agent.py`) — Detects warning/critical threshold breaches across temperature, vibration, and RPM.
2. **Predictive Intelligence Agent** (`backend/agents/predictive_agent.py`) — Calculates a transparent, deterministic rule-based failure risk score (`0–100`).
3. **Decision-Making Agent** (`backend/agents/decision_agent.py`) — Evaluates factory business rules and enforces human approval for critical actions.
4. **Execution & Orchestration Agent** (`backend/agents/orchestration_agent.py`) — Coordinates all agents, persists records to SQLite, enforces approval gating (`pending_approval`), records approvals/rejections, and triggers optional advisory NVIDIA Nemotron enrichment.
5. **NVIDIA Nemotron Advisory Service** (`backend/services/nvidia_service.py`) — Calls `nvidia/nemotron-3.5-super-vl-120b-a12b` via NVIDIA's OpenAI-compatible API strictly for failure explanations and preventive recommendations. Never alters `risk_score`, `decision_type`, or `requires_approval`.

---

## Environment Variables (`.env`)

Create a `.env` file in the project root (already ignored by `.gitignore`):

```env
NVIDIA_API_KEY=nvapi-your-actual-key-here
NVIDIA_MODEL=nvidia/nemotron-3.5-super-vl-120b-a12b
NVIDIA_BASE_URL=https://integrate.api.nvidia.com/v1
NVIDIA_ENABLED=true
NVIDIA_TIMEOUT_SECONDS=30
NVIDIA_MAX_TOKENS=3000
NVIDIA_TEMPERATURE=0.2

# n8n Community Edition Integration (server-side only; never exposed to Streamlit)
N8N_WEBHOOK_URL=http://127.0.0.1:5678/webhook/smart-factory
N8N_HEALTH_URL=http://127.0.0.1:5678/healthz
N8N_TIMEOUT_SECONDS=15
N8N_DUPLICATE_COOLDOWN_SECONDS=3
# Optional shared secret sent as X-Webhook-Token header
N8N_WEBHOOK_AUTH_TOKEN=
# Optional base URL override for resuming Docker n8n Wait nodes from host FastAPI
# Example: http://127.0.0.1:5678
N8N_RESUME_BASE_URL=
# Comma-separated allowlist of permitted n8n callback hosts (SSRF protection)
N8N_ALLOWED_RESUME_HOSTS=127.0.0.1,localhost,host.docker.internal,n8n,your-tunnel.trycloudflare.com
```

> Never commit `.env` or expose `NVIDIA_API_KEY` in logs, API responses, or database records. The backend redacts credentials automatically before logging or persisting.

---

## Running the Project

Activate the virtual environment:

```bash
source .venv/bin/activate
```

### 1. Start the FastAPI Backend

```bash
uvicorn backend.main:app --reload --host 127.0.0.1 --port 8000
```

- OpenAPI Docs: `http://127.0.0.1:8000/docs`

### 2. Start the Streamlit Dashboard

```bash
streamlit run frontend/dashboard.py
```

- Dashboard URL: `http://localhost:8501`

### 3. Test Standalone NVIDIA Connectivity

```bash
python test_nvidia.py
```

---

## API Endpoints

| Method | Endpoint | Description |
| :--- | :--- | :--- |
| `GET` | `/health` | Service and SQLite health status |
| `GET` | `/machine/sensor-data` | Retrieve latest sensor readings (`machine_id`, `limit`) |
| `POST` | `/machine/simulate` | Generate and store simulated telemetry (`normal`/`warning`/`critical`) |
| `POST` | `/agents/run` | Run full multi-agent pipeline (`include_ai_insights` optional override; defaults to auto on `warning`/`critical`) |
| `POST` | `/actions/{action_id}/approve` | Approve & simulate-execute a pending critical action |
| `POST` | `/actions/{action_id}/reject` | Reject a pending critical action (never executed) |
| `GET` | `/ai-insights` | Read-only historical AI insights (`machine_id`, `status`, `reading_id`, `limit`) |
| `GET` | `/ai-insights/{insight_id}` | Read-only single AI insight detail |
| `GET` | `/workflow/status` | Live n8n connectivity, `pending_waits`, and secret-free sync status |
| `POST` | `/workflow/trigger` | Validate scenario/machine ID and trigger `N8N_WEBHOOK_URL` (cooldown dedup `409`, async Wait-node safe) |
| `POST` | `/workflow/register-wait` | Server-to-server n8n callback correlating `$execution.resumeUrl` to a pending `action_id` (URL never exposed) |

---

## n8n Workflow Integration

### Architecture (Non-Circular)

```text
Streamlit Dashboard (Agent Intelligence page — no URLs or secrets)
    └── POST /workflow/trigger { machine_id, scenario }
            └── FastAPI (reads N8N_WEBHOOK_URL from root .env)
                    └── POST http://127.0.0.1:5678/webhook/smart-factory
                            └── n8n: Smart Factory Agentic AI Orchestration
                                    └── POST /agents/run
                                            ├── 4 Python Agents + SQLite
                                            ├── Advisory NVIDIA Nemotron (warning/critical)
                                            └── Critical → pending_approval + Human Approval Wait Node
```

### Activating the Existing Workflow

1. Open n8n at `http://127.0.0.1:5678` (running via Docker).
2. Open **Smart Factory Agentic AI Orchestration** and toggle it **Active** so the production webhook (`POST /webhook/smart-factory`) is registered.
3. Add `N8N_WEBHOOK_URL=http://127.0.0.1:5678/webhook/smart-factory` to your root `.env` file (use the **production** `/webhook/` URL, never `/webhook-test/`).
4. Restart FastAPI (`uvicorn backend.main:app --reload --host 127.0.0.1 --port 8000`).

### Triggering Automation from the Dashboard

1. Open **http://localhost:8501** → **Agent Intelligence**.
2. Confirm **n8n: Connected** and **Ready** badges appear in **n8n Workflow Automation**.
3. Enter a valid Machine ID (e.g., `CNC-MILL-01`), pick **Normal**, **Warning**, or **Critical**, and click **Run Automation**.
4. For **Critical** scenarios, the workflow pauses at the human approval gate (`Pending Approval`). Open **Human Approval** to approve or reject explicitly; FastAPI updates SQLite and resumes the exact correlated n8n Wait node automatically.

### Exact n8n `3.4.4` Canvas Configuration (Manual One-Time Update)

Verified against your running Docker container (`n8n 3.4.4`, where both `$execution.resumeUrl` and `$execution.resumeFormUrl` include `resumeToken` before the Wait node executes):

1. **Webhook node (`smart-factory`):**
   - HTTP Method: `POST`, Path: `smart-factory`
   - Respond: `Immediately` (prevents dashboard hanging on Wait nodes)
   - Production URL (via Cloudflare Quick Tunnel): `https://<your-tunnel>.trycloudflare.com/webhook/smart-factory`

2. **Original `HTTP Request` node (`POST /agents/run`):**
   - Method: `POST`, URL: `http://host.docker.internal:8000/agents/run`
   - JSON Body (forwards `trigger_id` from Webhook so FastAPI preserves correlation!):
     ```json
     {
       "machine_id": "{{ $json.body.machine_id }}",
       "scenario": "{{ $json.body.scenario }}",
       "trigger_id": "{{ $json.body.trigger_id }}"
     }
     ```

3. **IF node (Critical / Requires Approval):**
   - Condition: `{{ $json.decision.requires_approval }}` is `true`

4. **`HTTP Request1` node (right before the Wait node on the `true` branch):**
   - Method: `POST`, URL: `http://host.docker.internal:8000/workflow/register-wait`
   - Optional Header (only if `N8N_WEBHOOK_AUTH_TOKEN` is set in `.env`): `X-Webhook-Token: <your-token>`
   - **JSON Body (use explicit node references so `HTTP Request1` never loses original IDs!):**
     - If your Wait node uses **`Resume: On Form Submitted`**:
       ```json
       {
         "action_id": "{{ $('IF').item.json.decision.action_id }}",
         "trigger_id": "{{ $('Webhook').item.json.body.trigger_id }}",
         "execution_id": "{{ $execution.id }}",
         "resume_url": "{{ $execution.resumeFormUrl }}"
       }
       ```
     - If your Wait node uses **`Resume: On Webhook Call`**:
       use `"resume_url": "{{ $execution.resumeUrl }}"` instead.
   - *(Tip: if your original `HTTP Request` node has a custom name, replace `$('IF')` with that node's name — e.g., `$('HTTP Request').item.json.decision.action_id` and `$('HTTP Request').item.json.trigger_id`.)*

5. **Wait node settings:**
   - **If `Resume: On Form Submitted`:** FastAPI automatically detects `/form-waiting/` and submits form-encoded fields: `decision` (`approve`/`reject`), `reviewer`, `note`, `action_id`, `trigger_id`. Ensure your form field names match `decision`, `reviewer`, `note`.
   - **If `Resume: On Webhook Call` (`POST`):** FastAPI sends JSON `{ action_id, trigger_id, execution_id, decision, approved, rejected, execution_status, executed, reviewer, note, reviewed_at }`.
   - Downstream approval/rejection IF branch:
     - Form mode: `{{ $json.decision === 'approve' }}` vs `{{ $json.decision === 'reject' }}`
     - Webhook mode: `{{ $json.body.decision === 'approve' }}` vs `{{ $json.body.decision === 'reject' }}`

6. **Docker Networking & Cloudflare Quick Tunnel:**
   - Add to root `.env`:
     ```env
     N8N_WEBHOOK_URL=https://<your-tunnel>.trycloudflare.com/webhook/smart-factory
     N8N_ALLOWED_RESUME_HOSTS=127.0.0.1,localhost,host.docker.internal,n8n,<your-tunnel>.trycloudflare.com
     N8N_RESUME_BASE_URL=http://127.0.0.1:5678
     ```
   - `N8N_RESUME_BASE_URL=http://127.0.0.1:5678` lets FastAPI resume the local Docker n8n Wait node directly without depending on an expiring Cloudflare tunnel round-trip.
   - **Important:** `uvicorn --reload` watches `.py` files, **not `.env`**. Always restart FastAPI after changing `.env`!

### Troubleshooting

- **Button disabled / `Not Configured`:** Add `N8N_WEBHOOK_URL` to root `.env` and restart FastAPI.
- **`HTTP 404` from n8n:** The workflow is inactive or pointing at `/webhook-test/`. Toggle the workflow **Active** in n8n and use `/webhook/smart-factory`.
- **`n8n Offline`:** Start your Docker container (`docker start n8n`) and verify `http://127.0.0.1:5678/healthz` returns `200`.
- **Wait-node timeout (`Submitted` status):** Expected if n8n holds the HTTP response while waiting for human approval; check **Human Approval** and **Execution History** for progress.
- **`HTTP 409 Conflict`:** Rapid duplicate trigger inside the 3-second cooldown window; wait briefly and retry.

---

## SQLite Database Schema (`database/smart_factory.db`)

Existing tables:
- `sensor_readings`
- `anomaly_reports`
- `risk_assessments`
- `decisions`
- `executions`
- `audit_logs`

### Level 2B Table: `ai_insights`

Stores historical advisory AI outputs separately from official rule-based risk assessments:

| Column | Type | Notes |
| :--- | :--- | :--- |
| `insight_id` | `TEXT PRIMARY KEY` | Unique prefixed ID (`ai-...`) |
| `reading_id` | `TEXT` | FK → `sensor_readings.reading_id` (nullable) |
| `report_id` | `TEXT` | FK → `anomaly_reports.report_id` (nullable) |
| `assessment_id` | `TEXT` | FK → `risk_assessments.assessment_id` (nullable) |
| `action_id` | `TEXT` | FK → `decisions.action_id` (nullable, unique when non-null) |
| `machine_id` | `TEXT NOT NULL` | Target machine identifier |
| `source` | `TEXT NOT NULL` | `nvidia_nemotron` or `rule_based_fallback` |
| `model` | `TEXT` | Model identifier |
| `status` | `TEXT NOT NULL` | `success`, `skipped_normal`, `disabled`, `missing_key`, `auth_error`, `rate_limited`, `timeout`, `connection_error`, `api_error`, `invalid_response` |
| `available` | `INTEGER NOT NULL` | `1` if valid AI guidance returned, else `0` |
| `failure_explanation` | `TEXT NOT NULL` | Secret-redacted failure explanation |
| `likely_causes_json` | `TEXT NOT NULL` | JSON array of likely causes |
| `preventive_recommendations_json` | `TEXT NOT NULL` | JSON array of preventive actions |
| `confidence_note` | `TEXT NOT NULL` | Caveat/advisory note |
| `latency_ms` | `REAL` | API latency in milliseconds |
| `prompt_tokens` / `completion_tokens` / `total_tokens` | `INTEGER` | Token usage metadata |
| `error_message` | `TEXT` | Secret-redacted error summary |
| `created_at` | `TEXT NOT NULL` | ISO-8601 UTC timestamp |

Indexes: `machine_id`, `reading_id`, `action_id` (unique where non-null), `status`, `created_at DESC`.

---

## Dashboard Features (8 Pages)

- **Overview** — Validated KPIs (invalid IDs like `"critical"` excluded read-only), factory health gauge (`100 − avg latest risk`), non-overlapping health donut, alerts, decisions, and simulator.
- **Machine Monitoring** — Interactive Temperature, Vibration, and RPM trend charts with threshold reference lines.
- **Predictive Maintenance** — **Rule-Based Official Assessment** (risk gauge, breakdown, recommendations, history) plus **NVIDIA Nemotron – AI Maintenance Advisory** panel.
- **Agent Intelligence** — 6-stage pipeline visualization, 4 agent cards, live runner, NVIDIA service metrics (availability, success/failed counts, requests, avg latency, total tokens), and filterable **Historical AI Insights** viewer.
- **Human Approval** — Strictly separates **Rule-Based Official Assessment**, **AI Advisory – NVIDIA Nemotron**, and **Human Approval Status** with two-step Approve/Reject confirmation.
- **Execution History** — Status filters, distribution charts, execution records, and immutable audit log viewer.
- **Digital Twin** — Interactive simulated CNC schematic synced to live telemetry (ready for future OpenUSD / Omniverse integration).
- **System Settings** — Runtime API URL, Raw vs. Validated SQLite table counts, thresholds, and integration status matrix.

---

## AI Safety & Human-in-the-Loop Policy

- **Deterministic risk scoring is authoritative:** NVIDIA Nemotron runs *after* `RiskAssessment`, `Decision`, and `ExecutionResult` safety gating are computed and persisted.
- **No autonomous AI execution:** AI recommendations never trigger machine commands or auto-approve pending actions.
- **Graceful fallback:** Timeouts, rate limits, auth failures, or invalid JSON return a structured `rule_based_fallback` record in `ai_insights` without interrupting the FastAPI pipeline.
- **Read-only dashboard:** Streamlit opens SQLite in `mode=ro` URI mode; all mutations flow exclusively through FastAPI.

---

## Running Tests

```bash
.venv/bin/python -m unittest discover -s tests -v
```

---

## Known Limitations & Production Notes

- **Localhost-only API:** FastAPI currently has no authentication, rate limiting, or CORS middleware. Do not expose port `8000` publicly without adding API authentication, TLS, and rate limiting.
- **Simulated telemetry & execution:** All sensor readings and machine commands are simulated; no real industrial machinery is connected.
- **n8n workflow export:** Docker `n8n` runs locally on `127.0.0.1:5678`, but the workflow JSON must be exported manually into `n8n/` (excluding credentials) for version control.
- **Planned / Optional components:** Ollama (`0.40.16` client on host, not integrated), OpenUSD / NVIDIA Omniverse, Isaac Sim, and NeMo Guardrails are not yet integrated.
- **QA Audit Reports:** See [docs/qa_audit/qa_master_report.md](docs/qa_audit/qa_master_report.md) for the complete SQA audit and release checklist.
