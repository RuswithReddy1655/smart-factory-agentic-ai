"""Secure server-side integration service for the existing n8n workflow.

Security & safety guarantees:
- Reads N8N_WEBHOOK_URL and optional N8N_WEBHOOK_AUTH_TOKEN exclusively from server env.
- Never exposes webhook URLs, headers, or tokens in logs, SQLite, or API responses.
- Enforces duplicate-submission protection via a per-(machine_id, scenario) cooldown.
- Handles n8n Wait nodes asynchronously so FastAPI/Streamlit never hang indefinitely.
- Preserves all Python agent decisions, NVIDIA advisory separation, and human approvals.
"""

from __future__ import annotations

import hmac
import logging
import re
import threading
import time
from typing import Any
from urllib.parse import urlparse, urlunparse

import requests

from backend.config import N8nConfig, load_n8n_config
from backend.database import Database
from backend.models import (
    ActionStatus,
    AuditLogEntry,
    ExecutionResult,
    ScenarioType,
    WorkflowApprovalStatus,
    WorkflowExecutionStatus,
    WorkflowStatusResponse,
    WorkflowSyncStatus,
    WorkflowTriggerResult,
    WorkflowWaitRegisterResponse,
    utc_now,
)

logger = logging.getLogger(__name__)


class DuplicateWorkflowTriggerError(RuntimeError):
    """Raised when an identical trigger is submitted inside the cooldown window."""


class WaitRegistrationError(ValueError):
    """Raised when an n8n Wait callback registration fails validation."""


class WaitRegistrationNotFoundError(LookupError):
    """Raised when registering a Wait callback for an unknown action_id."""


class WaitRegistrationConflictError(RuntimeError):
    """Raised on already-reviewed actions or trigger_id correlation mismatches."""


class WaitRegistrationPendingError(RuntimeError):
    """Raised when approving/rejecting an n8n-linked action before Wait registration completes."""


def _sanitize_n8n_text(text: str, config: N8nConfig, extra_secret: str = "") -> str:
    """Redact webhook URLs, Wait resume URLs, auth tokens, and bearer credentials."""
    sanitized = str(text)
    if config.webhook_url:
        sanitized = sanitized.replace(config.webhook_url, "[REDACTED_WEBHOOK_URL]")
    if config.auth_token:
        sanitized = sanitized.replace(config.auth_token, "[REDACTED]")
    if extra_secret:
        sanitized = sanitized.replace(extra_secret, "[REDACTED_RESUME_URL]")
    sanitized = re.sub(
        r"https?://[^\s'\"]+/(?:webhook(?:-test|-waiting)?|form-waiting)/[^\s'\"]+",
        "[REDACTED_WEBHOOK_URL]",
        sanitized,
        flags=re.IGNORECASE,
    )
    sanitized = re.sub(
        r"(Bearer\s+)[A-Za-z0-9._~+/=-]+",
        r"\1[REDACTED]",
        sanitized,
        flags=re.IGNORECASE,
    )
    return sanitized


def _extract_nested(payload: dict[str, Any], *path: str) -> Any:
    current: Any = payload
    for key in path:
        if not isinstance(current, dict):
            return None
        current = current.get(key)
    return current


class N8nWorkflowService:
    """Coordinates FastAPI <-> existing n8n webhook triggers and status checks."""

    def __init__(
        self,
        config: N8nConfig | None = None,
        db: Database | None = None,
        http_session: Any | None = None,
    ) -> None:
        self.config = config or load_n8n_config()
        self.db = db
        self._http = http_session or requests
        self._lock = threading.Lock()
        self._last_trigger_ts: dict[tuple[str, str], float] = {}
        self._recent_triggers: list[WorkflowTriggerResult] = []

    def check_health(self) -> bool:
        """Check whether the local n8n instance responds on /healthz."""
        try:
            resp = self._http.get(self.config.health_url, timeout=2.5)
            return 200 <= resp.status_code < 300
        except Exception:
            return False

    def trigger_workflow(
        self,
        *,
        machine_id: str,
        scenario: ScenarioType,
        include_ai_insights: bool | None = None,
    ) -> WorkflowTriggerResult:
        """Forward a validated scenario request to the configured n8n production webhook."""
        now = utc_now()
        dedup_key = (machine_id, scenario.value)

        if self.config.duplicate_cooldown_seconds > 0:
            with self._lock:
                last_mono = self._last_trigger_ts.get(dedup_key)
                current_mono = time.monotonic()
                if (
                    last_mono is not None
                    and (current_mono - last_mono) < self.config.duplicate_cooldown_seconds
                ):
                    remaining = round(
                        self.config.duplicate_cooldown_seconds - (current_mono - last_mono), 1
                    )
                    raise DuplicateWorkflowTriggerError(
                        f"Duplicate trigger ignored for {machine_id} ({scenario.value}). "
                        f"Please wait {remaining}s before triggering again."
                    )
                self._last_trigger_ts[dedup_key] = current_mono

        if not self.config.webhook_configured:
            result = WorkflowTriggerResult(
                machine_id=machine_id,
                scenario=scenario,
                workflow_status=WorkflowExecutionStatus.FAILED,
                message=(
                    "n8n webhook URL is not configured on the backend. "
                    "Set N8N_WEBHOOK_URL in the root .env file and restart FastAPI."
                ),
                timestamp=now,
                error_summary="N8N_WEBHOOK_URL is not configured.",
            )
            self._record_trigger(result)
            return result

        # Construct trigger ID ahead of outbound call so n8n can correlate logs if desired.
        base = WorkflowTriggerResult(
            machine_id=machine_id,
            scenario=scenario,
            workflow_status=WorkflowExecutionStatus.SUBMITTED,
            message="Trigger submitted to n8n workflow.",
            timestamp=now,
        )

        outbound_payload: dict[str, Any] = {
            "trigger_id": base.trigger_id,
            "machine_id": machine_id,
            "scenario": scenario.value,
            "source": "smart_factory_dashboard",
        }
        if include_ai_insights is not None:
            outbound_payload["include_ai_insights"] = include_ai_insights

        headers = {"Content-Type": "application/json"}
        if self.config.auth_token:
            headers["X-Webhook-Token"] = self.config.auth_token

        try:
            response = self._http.post(
                self.config.webhook_url,
                json=outbound_payload,
                headers=headers,
                timeout=self.config.timeout_seconds,
            )
        except requests.exceptions.Timeout:
            # Common and expected when an n8n workflow pauses at a human approval Wait node.
            result = base.model_copy(
                update={
                    "workflow_status": WorkflowExecutionStatus.SUBMITTED,
                    "asynchronous": True,
                    "message": (
                        "Workflow trigger accepted, but n8n is still running or awaiting human "
                        "approval (Wait node). Check Human Approval and Execution History for updates."
                    ),
                    "error_summary": None,
                }
            )
            self._record_trigger(result)
            return result
        except requests.exceptions.ConnectionError as exc:
            safe_err = _sanitize_n8n_text(str(exc), self.config)
            logger.warning("n8n webhook connection error: %s", safe_err)
            result = base.model_copy(
                update={
                    "workflow_status": WorkflowExecutionStatus.FAILED,
                    "message": "Unable to reach the configured n8n webhook service.",
                    "error_summary": f"Connection error: {safe_err}",
                }
            )
            self._record_trigger(result)
            return result
        except requests.RequestException as exc:
            safe_err = _sanitize_n8n_text(str(exc), self.config)
            logger.warning("n8n webhook request error: %s", safe_err)
            result = base.model_copy(
                update={
                    "workflow_status": WorkflowExecutionStatus.FAILED,
                    "message": "Request to n8n workflow failed.",
                    "error_summary": safe_err,
                }
            )
            self._record_trigger(result)
            return result

        if not (200 <= response.status_code < 300):
            hint = ""
            if response.status_code == 404:
                hint = (
                    " Ensure the 'Smart Factory Agentic AI Orchestration' workflow is Active "
                    "and N8N_WEBHOOK_URL points to the production '/webhook/smart-factory' URL."
                )
            safe_body = _sanitize_n8n_text((response.text or "")[:300], self.config)
            result = base.model_copy(
                update={
                    "workflow_status": WorkflowExecutionStatus.FAILED,
                    "http_status": response.status_code,
                    "message": f"n8n webhook returned HTTP {response.status_code}.{hint}",
                    "error_summary": safe_body or f"HTTP {response.status_code}",
                }
            )
            self._record_trigger(result)
            return result

        try:
            body = response.json()
        except ValueError:
            body = None

        result = self._normalize_success_response(base, response.status_code, body)
        self._record_trigger(result)
        return result

    def _normalize_success_response(
        self,
        base: WorkflowTriggerResult,
        http_status: int,
        body: Any,
    ) -> WorkflowTriggerResult:
        """Map either an immediate n8n acknowledgment or full orchestration JSON."""
        done_at = utc_now()
        if not isinstance(body, dict):
            return base.model_copy(
                update={
                    "workflow_status": WorkflowExecutionStatus.SUBMITTED,
                    "http_status": http_status,
                    "asynchronous": True,
                    "message": "n8n workflow started asynchronously (no JSON result returned yet).",
                }
            )

        # Unwrap single-element n8n Respond to Webhook shapes if wrapped in "data" / "result"
        payload = body
        if isinstance(body.get("result"), dict):
            payload = body["result"]
        elif isinstance(body.get("data"), dict) and "execution" in body["data"]:
            payload = body["data"]

        reading_id = _extract_nested(payload, "reading", "reading_id") or payload.get("reading_id")
        temperature = _extract_nested(payload, "reading", "temperature")
        vibration = _extract_nested(payload, "reading", "vibration")
        rpm = _extract_nested(payload, "reading", "rpm")
        anomaly_status = _extract_nested(payload, "anomaly_report", "status") or payload.get("anomaly_status")
        risk_score = _extract_nested(payload, "risk_assessment", "risk_score")
        if risk_score is None:
            risk_score = payload.get("risk_score")
        risk_level = _extract_nested(payload, "risk_assessment", "risk_level") or payload.get("risk_level")
        decision_type = _extract_nested(payload, "decision", "decision_type") or payload.get("decision_type")
        action_id = _extract_nested(payload, "decision", "action_id") or payload.get("action_id")
        exec_status = _extract_nested(payload, "execution", "status") or payload.get("execution_status")
        req_approval = _extract_nested(payload, "decision", "requires_approval")
        if req_approval is None:
            req_approval = payload.get("requires_approval")
        ai_status = _extract_nested(payload, "ai_insight", "status") or payload.get("ai_status")
        ai_available = _extract_nested(payload, "ai_insight", "available")
        if ai_available is None:
            ai_available = payload.get("ai_available")

        # Determine clear workflow status from actual backend/n8n response
        raw_wf_msg = str(payload.get("message") or "").lower()
        if exec_status == "pending_approval":
            wf_status = WorkflowExecutionStatus.PENDING_APPROVAL
            asynchronous = True
            completed_at = None
            message = (
                "Workflow completed analysis and is paused at Human Approval. "
                "Approve or reject the pending action in the Human Approval Center."
            )
        elif exec_status == "rejected":
            wf_status = WorkflowExecutionStatus.REJECTED
            asynchronous = False
            completed_at = done_at
            message = "Workflow ended with human rejection; critical action was NOT executed."
        elif exec_status in {"executed", "approved_and_executed"}:
            wf_status = WorkflowExecutionStatus.COMPLETED
            asynchronous = False
            completed_at = done_at
            message = "n8n workflow completed successfully."
        elif "started" in raw_wf_msg or "workflow was started" in raw_wf_msg:
            wf_status = WorkflowExecutionStatus.SUBMITTED
            asynchronous = True
            completed_at = None
            message = (
                "n8n workflow started asynchronously. Telemetry, risk, and approvals will "
                "update automatically in SQLite as the workflow runs."
            )
        elif reading_id or risk_score is not None:
            wf_status = WorkflowExecutionStatus.RUNNING
            asynchronous = True
            completed_at = None
            message = "Workflow returned partial pipeline state; check latest DB status."
        else:
            wf_status = WorkflowExecutionStatus.SUBMITTED
            asynchronous = True
            completed_at = None
            message = str(payload.get("message") or "Trigger accepted by n8n workflow.")

        return base.model_copy(
            update={
                "workflow_status": wf_status,
                "http_status": http_status,
                "asynchronous": asynchronous,
                "completed_at": completed_at,
                "message": _sanitize_n8n_text(message, self.config),
                "reading_id": reading_id,
                "temperature": float(temperature) if temperature is not None else None,
                "vibration": float(vibration) if vibration is not None else None,
                "rpm": float(rpm) if rpm is not None else None,
                "anomaly_status": anomaly_status,
                "risk_score": float(risk_score) if risk_score is not None else None,
                "risk_level": risk_level,
                "decision_type": decision_type,
                "action_id": action_id,
                "execution_status": exec_status,
                "requires_approval": bool(req_approval) if req_approval is not None else None,
                "ai_status": ai_status,
                "ai_available": bool(ai_available) if ai_available is not None else None,
            }
        )

    def _record_trigger(self, result: WorkflowTriggerResult) -> None:
        with self._lock:
            self._recent_triggers.insert(0, result)
            self._recent_triggers = self._recent_triggers[:20]

        if self.db is not None:
            try:
                self.db.save_audit_log(
                    AuditLogEntry(
                        event_type="n8n_workflow_trigger",
                        machine_id=result.machine_id,
                        action_id=result.action_id,
                        details={
                            "trigger_id": result.trigger_id,
                            "scenario": result.scenario.value,
                            "workflow_status": result.workflow_status.value,
                            "http_status": result.http_status,
                            "asynchronous": result.asynchronous,
                            "reading_id": result.reading_id,
                            "execution_status": result.execution_status,
                            "error_summary": result.error_summary,
                        },
                        timestamp=result.timestamp,
                    )
                )
            except Exception as exc:
                logger.warning("Failed to record n8n trigger audit log: %s", type(exc).__name__)

    def get_status(self) -> WorkflowStatusResponse:
        """Return live n8n availability and enriched recent trigger state (no secrets)."""
        reachable = self.check_health()
        configured = self.config.webhook_configured
        if not configured:
            automation_status = "not_configured"
        elif not reachable:
            automation_status = "n8n_offline"
        else:
            automation_status = "ready"

        with self._lock:
            recent = [self._enrich_from_db(item) for item in self._recent_triggers]

        approval_syncs: list[WorkflowApprovalStatus] = []
        pending_waits = 0
        if self.db is not None:
            try:
                approval_syncs = self.db.list_workflow_approval_statuses(limit=50)
                pending_waits = sum(
                    1
                    for rec in approval_syncs
                    if rec.workflow_sync_status == WorkflowSyncStatus.WAITING_FOR_APPROVAL
                )
            except Exception as exc:
                logger.warning("Failed to list workflow approval statuses: %s", type(exc).__name__)

        return WorkflowStatusResponse(
            automation_status=automation_status,
            n8n_reachable=reachable,
            webhook_configured=configured,
            latest_trigger=recent[0] if recent else None,
            recent_triggers=recent,
            pending_waits=pending_waits,
            approval_syncs=approval_syncs,
        )

    def verify_callback_token(self, provided_token: str | None) -> bool:
        """Validate optional X-Webhook-Token using constant-time comparison."""
        if not self.config.auth_token:
            return True
        if not provided_token:
            return False
        return hmac.compare_digest(provided_token.strip(), self.config.auth_token)

    def _allowed_resume_hosts(self) -> set[str]:
        hosts = {h.strip().lower() for h in self.config.allowed_resume_hosts if h.strip()}
        for candidate in (
            self.config.webhook_url,
            self.config.health_url,
            self.config.resume_base_url,
        ):
            if candidate:
                parsed = urlparse(candidate)
                if parsed.hostname:
                    hosts.add(parsed.hostname.lower())
        return hosts

    def _validate_resume_url(self, resume_url: str) -> str:
        cleaned = (resume_url or "").strip()
        if not cleaned or any(ch.isspace() or ord(ch) < 32 for ch in cleaned):
            raise WaitRegistrationError("resume_url must not be empty or contain whitespace/control characters.")
        parsed = urlparse(cleaned)
        if parsed.scheme not in {"http", "https"}:
            raise WaitRegistrationError("resume_url must use http or https scheme.")
        if parsed.username or parsed.password:
            raise WaitRegistrationError("resume_url must not contain embedded credentials.")
        if parsed.fragment:
            raise WaitRegistrationError("resume_url must not contain URL fragments.")
        try:
            port = parsed.port
        except ValueError as exc:
            raise WaitRegistrationError("resume_url contains an invalid port.") from exc
        if port is not None and not (1 <= port <= 65535):
            raise WaitRegistrationError("resume_url port must be between 1 and 65535.")
        hostname = (parsed.hostname or "").lower()
        if not hostname:
            raise WaitRegistrationError("resume_url must include a valid hostname.")
        allowed_hosts = self._allowed_resume_hosts()
        if hostname not in allowed_hosts:
            logger.warning(
                "Rejected resume_url hostname=%r (allowed=%s)",
                hostname,
                sorted(allowed_hosts),
            )
            raise WaitRegistrationError(
                "resume_url host is not in the allowed n8n host list."
            )
        path_lower = (parsed.path or "").lower()
        if "/webhook-waiting/" not in path_lower and "/form-waiting/" not in path_lower:
            raise WaitRegistrationError(
                "resume_url path must target an n8n Wait endpoint (/webhook-waiting/ or /form-waiting/)."
            )
        return cleaned

    def _rewrite_resume_url_if_needed(self, resume_url: str) -> str:
        """Optionally swap scheme/host/port via N8N_RESUME_BASE_URL for Docker networking."""
        if not self.config.resume_base_url:
            return resume_url
        base = urlparse(self.config.resume_base_url)
        target = urlparse(resume_url)
        if base.scheme not in {"http", "https"} or not base.netloc:
            return resume_url
        return urlunparse(
            (base.scheme, base.netloc, target.path, target.params, target.query, "")
        )

    def register_wait_callback(
        self,
        *,
        action_id: str,
        resume_url: str,
        trigger_id: str | None = None,
        execution_id: str | None = None,
    ) -> WorkflowWaitRegisterResponse:
        """Correlate a paused n8n Wait node resume URL strictly to an exact pending action_id."""
        if self.db is None:
            raise RuntimeError("Database is required for workflow approval synchronization.")

        decision = self.db.get_decision(action_id)
        if decision is None:
            raise WaitRegistrationNotFoundError(f"Action '{action_id}' was not found.")
        if not decision.requires_approval:
            raise WaitRegistrationError(
                f"Action '{action_id}' does not require human approval and cannot register a Wait node."
            )

        execution = self.db.get_execution_by_action_id(action_id)
        if execution is None or execution.status != ActionStatus.PENDING_APPROVAL:
            current = execution.status.value if execution else "missing"
            raise WaitRegistrationConflictError(
                f"Action '{action_id}' is not pending approval (status='{current}')."
            )

        safe_url = self._validate_resume_url(resume_url)

        clean_trigger_id = (trigger_id or "").strip()
        if not clean_trigger_id:
            raise WaitRegistrationError(
                "trigger_id is required when registering an n8n Wait callback."
            )

        existing_internal = self.db.get_workflow_approval_internal(action_id)
        existing = existing_internal[0] if existing_internal is not None else None
        existing_url = existing_internal[1] if existing_internal is not None else None
        if existing is not None and existing.trigger_id and existing.trigger_id != clean_trigger_id:
            raise WaitRegistrationConflictError(
                f"Correlation mismatch: action '{action_id}' is already linked to a different trigger_id."
            )

        clean_execution_id = (execution_id or "").strip() or None
        if (
            existing is not None
            and existing.execution_id
            and clean_execution_id
            and existing.execution_id != clean_execution_id
        ):
            raise WaitRegistrationConflictError(
                f"Correlation mismatch: action '{action_id}' is already linked to a different execution_id."
            )

        # Exact idempotent retry: same action, trigger, execution, and Wait callback URL.
        if (
            existing is not None
            and existing.workflow_sync_status == WorkflowSyncStatus.WAITING_FOR_APPROVAL
            and existing.trigger_id == clean_trigger_id
            and existing.execution_id == clean_execution_id
            and existing_url == safe_url
        ):
            return WorkflowWaitRegisterResponse(
                registered=True,
                action_id=action_id,
                trigger_id=existing.trigger_id,
                execution_id=existing.execution_id,
                workflow_sync_status=existing.workflow_sync_status,
                message=f"n8n Wait callback already registered for action '{action_id}'.",
            )

        saved = self.db.upsert_workflow_approval(
            action_id=action_id,
            trigger_id=clean_trigger_id,
            execution_id=clean_execution_id,
            resume_url=safe_url,
            workflow_sync_status=WorkflowSyncStatus.WAITING_FOR_APPROVAL,
            last_error=None,
        )

        # Link the in-memory recent trigger record when trigger_id matches
        if trigger_id:
            with self._lock:
                for idx, trig in enumerate(self._recent_triggers):
                    if trig.trigger_id == trigger_id:
                        self._recent_triggers[idx] = trig.model_copy(
                            update={
                                "action_id": action_id,
                                "execution_status": ActionStatus.PENDING_APPROVAL.value,
                                "requires_approval": True,
                                "workflow_status": WorkflowExecutionStatus.PENDING_APPROVAL,
                                "asynchronous": True,
                                "message": (
                                    "n8n workflow paused at Human Approval Wait node and linked "
                                    f"to action '{action_id}'."
                                ),
                            }
                        )
                        break

        self.db.save_audit_log(
            AuditLogEntry(
                event_type="n8n_wait_registered",
                machine_id=decision.machine_id,
                action_id=action_id,
                details={
                    "trigger_id": saved.trigger_id,
                    "execution_id": saved.execution_id,
                    "workflow_sync_status": saved.workflow_sync_status.value,
                    "has_resume_callback": True,
                },
            )
        )

        return WorkflowWaitRegisterResponse(
            registered=True,
            action_id=action_id,
            trigger_id=saved.trigger_id,
            execution_id=saved.execution_id,
            workflow_sync_status=saved.workflow_sync_status,
            message=f"n8n Wait callback registered for action '{action_id}'.",
        )

    def ensure_ready_for_human_review(self, action_id: str) -> None:
        """Block approval/rejection of n8n-triggered actions until Wait registration succeeds.

        Standalone actions (no trigger_id) remain approvable immediately. Unknown or
        already-reviewed actions return silently so the orchestrator emits 404/409.
        """
        if self.db is None:
            return
        execution = self.db.get_execution_by_action_id(action_id)
        if execution is None or execution.status != ActionStatus.PENDING_APPROVAL:
            return
        approval = self.db.get_workflow_approval_status(action_id)
        if approval is None or not (approval.trigger_id or "").strip():
            return
        if (
            approval.workflow_sync_status == WorkflowSyncStatus.WAITING_FOR_APPROVAL
            and approval.has_resume_callback
        ):
            return
        if approval.workflow_sync_status in {
            WorkflowSyncStatus.SYNC_FAILED,
            WorkflowSyncStatus.EXPIRED,
        }:
            raise WaitRegistrationPendingError(
                f"Action '{action_id}' cannot be reviewed because n8n synchronization failed "
                f"(status='{approval.workflow_sync_status.value}')."
            )
        raise WaitRegistrationPendingError(
            f"Action '{action_id}' is waiting for n8n Wait node registration. "
            "Retry once registration completes."
        )

    def resume_workflow_for_action(
        self,
        *,
        action_id: str,
        decision: str,
        reviewer: str,
        note: str,
        execution: ExecutionResult,
    ) -> ExecutionResult:
        """Resume ONLY the exact n8n Wait node correlated with action_id."""
        if decision not in {"approve", "reject"}:
            raise ValueError(f"Unsupported resume decision '{decision}'.")

        if self.db is None:
            return execution.model_copy(
                update={
                    "n8n_sync_status": WorkflowSyncStatus.UNLINKED,
                    "n8n_resumed": False,
                    "n8n_sync_message": "Workflow sync unavailable (no database configured).",
                }
            )

        record_pair = self.db.get_workflow_approval_internal(action_id)
        if record_pair is None or not record_pair[1]:
            trigger_id = record_pair[0].trigger_id if record_pair else None
            msg = (
                f"Decision saved in SQLite, but no n8n Wait node callback is registered for "
                f"action '{action_id}'. If this action came from n8n, add the register-wait step."
            )
            self.db.upsert_workflow_approval(
                action_id=action_id,
                trigger_id=trigger_id,
                workflow_sync_status=WorkflowSyncStatus.UNLINKED,
                decision=decision,
                last_error=None,
            )
            return execution.model_copy(
                update={
                    "trigger_id": trigger_id,
                    "n8n_sync_status": WorkflowSyncStatus.UNLINKED,
                    "n8n_resumed": False,
                    "n8n_sync_message": msg,
                }
            )

        meta, raw_resume_url = record_pair
        # Prevent double-resuming an already-resumed workflow execution
        if meta.workflow_sync_status in {
            WorkflowSyncStatus.RESUMED_APPROVED,
            WorkflowSyncStatus.RESUMED_REJECTED,
            WorkflowSyncStatus.ALREADY_RESUMED,
        }:
            msg = f"n8n Wait node for action '{action_id}' was already resumed ({meta.workflow_sync_status.value})."
            return execution.model_copy(
                update={
                    "trigger_id": meta.trigger_id,
                    "n8n_sync_status": WorkflowSyncStatus.ALREADY_RESUMED,
                    "n8n_resumed": False,
                    "n8n_sync_message": msg,
                }
            )

        target_url = self._rewrite_resume_url_if_needed(raw_resume_url)
        now = utc_now()
        payload: dict[str, Any] = {
            "action_id": action_id,
            "trigger_id": meta.trigger_id,
            "execution_id": meta.execution_id,
            "decision": decision,
            "approved": decision == "approve",
            "rejected": decision == "reject",
            "execution_status": execution.status.value,
            "executed": execution.executed,
            "reviewer": reviewer,
            "note": note,
            "reviewed_at": execution.reviewed_at.isoformat() if execution.reviewed_at else now.isoformat(),
        }
        is_form_wait = "/form-waiting/" in target_url.lower()
        headers: dict[str, str] = {}
        if self.config.auth_token:
            headers["X-Webhook-Token"] = self.config.auth_token

        try:
            if is_form_wait:
                # n8n Wait node configured with "Resume: On Form Submitted" expects form fields.
                form_payload = {
                    "decision": decision,
                    "reviewer": reviewer,
                    "note": note,
                    "action_id": action_id,
                    "trigger_id": meta.trigger_id or "",
                }
                response = self._http.post(
                    target_url,
                    data=form_payload,
                    headers=headers,
                    timeout=self.config.timeout_seconds,
                    allow_redirects=False,
                )
            else:
                headers["Content-Type"] = "application/json"
                response = self._http.post(
                    target_url,
                    json=payload,
                    headers=headers,
                    timeout=self.config.timeout_seconds,
                    allow_redirects=False,
                )
        except requests.exceptions.Timeout:
            err = "Timed out while contacting the n8n Wait node resume endpoint."
            sync_status = WorkflowSyncStatus.SYNC_FAILED
            http_status = None
            resumed = False
            resumed_at = None
        except requests.exceptions.ConnectionError as exc:
            err = f"n8n is offline or unreachable: {_sanitize_n8n_text(str(exc), self.config, raw_resume_url)}"
            sync_status = WorkflowSyncStatus.SYNC_FAILED
            http_status = None
            resumed = False
            resumed_at = None
        except requests.RequestException as exc:
            err = _sanitize_n8n_text(str(exc), self.config, raw_resume_url)
            sync_status = WorkflowSyncStatus.SYNC_FAILED
            http_status = None
            resumed = False
            resumed_at = None
        else:
            http_status = response.status_code
            if 200 <= http_status < 300:
                sync_status = (
                    WorkflowSyncStatus.RESUMED_APPROVED
                    if decision == "approve"
                    else WorkflowSyncStatus.RESUMED_REJECTED
                )
                err = None
                resumed = True
                resumed_at = now
            elif http_status in {404, 410}:
                err = f"HTTP {http_status}: n8n Wait node execution expired or is no longer waiting."
                sync_status = WorkflowSyncStatus.EXPIRED
                resumed = False
                resumed_at = None
            elif http_status == 409:
                err = f"HTTP {http_status}: n8n execution was already resumed."
                sync_status = WorkflowSyncStatus.ALREADY_RESUMED
                resumed = False
                resumed_at = None
            else:
                body_snippet = _sanitize_n8n_text(
                    (response.text or "")[:240], self.config, raw_resume_url
                )
                err = f"HTTP {http_status}: {body_snippet or 'n8n resume request failed.'}"
                sync_status = WorkflowSyncStatus.SYNC_FAILED
                resumed = False
                resumed_at = None

        self.db.upsert_workflow_approval(
            action_id=action_id,
            trigger_id=meta.trigger_id,
            execution_id=meta.execution_id,
            workflow_sync_status=sync_status,
            decision=decision,
            last_http_status=http_status,
            last_error=err,
            resumed_at=resumed_at,
        )

        self.db.save_audit_log(
            AuditLogEntry(
                event_type="n8n_workflow_resume",
                machine_id=execution.machine_id,
                action_id=action_id,
                details={
                    "trigger_id": meta.trigger_id,
                    "execution_id": meta.execution_id,
                    "decision": decision,
                    "reviewer": reviewer,
                    "n8n_resumed": resumed,
                    "workflow_sync_status": sync_status.value,
                    "http_status": http_status,
                    "error_summary": err,
                },
                timestamp=now,
            )
        )

        if resumed:
            msg = (
                f"n8n Wait node for action '{action_id}' resumed with decision='{decision}'."
            )
        else:
            msg = f"SQLite updated ({execution.status.value}), BUT n8n Wait node did NOT resume: {err}"

        return execution.model_copy(
            update={
                "trigger_id": meta.trigger_id,
                "n8n_sync_status": sync_status,
                "n8n_resumed": resumed,
                "n8n_sync_message": msg,
            }
        )

    def _enrich_from_db(self, item: WorkflowTriggerResult) -> WorkflowTriggerResult:
        """Refresh execution status from SQLite if an async Wait-node action was reviewed."""
        if self.db is None or not item.action_id:
            return item
        try:
            execution = self.db.get_execution_by_action_id(item.action_id)
            if execution is None:
                return item
            updates: dict[str, Any] = {"execution_status": execution.status.value}
            if execution.status.value == "approved_and_executed":
                updates["workflow_status"] = WorkflowExecutionStatus.COMPLETED
                updates["completed_at"] = execution.executed_at or execution.reviewed_at
                updates["asynchronous"] = False
            elif execution.status.value == "rejected":
                updates["workflow_status"] = WorkflowExecutionStatus.REJECTED
                updates["completed_at"] = execution.reviewed_at
                updates["asynchronous"] = False
            elif execution.status.value == "pending_approval":
                updates["workflow_status"] = WorkflowExecutionStatus.PENDING_APPROVAL
            return item.model_copy(update=updates)
        except Exception:
            return item
