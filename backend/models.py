"""Pydantic data models for the Smart Factory Agentic AI Level 1 backend."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
import re
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, field_validator

_RESERVED_MACHINE_IDS = frozenset(
    {
        "normal",
        "warning",
        "critical",
        "test",
        "unknown",
        "none",
        "null",
        "n/a",
        "na",
        "string",
        "scenario",
    }
)
_VALID_MACHINE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{1,63}$")


def _validate_machine_id(value: str) -> str:
    cleaned = value.strip()
    if not cleaned:
        raise ValueError("machine_id must not be blank.")
    if cleaned.lower() in _RESERVED_MACHINE_IDS:
        raise ValueError(
            f"Invalid machine_id '{cleaned}': reserved scenario/placeholder name is not allowed."
        )
    if not _VALID_MACHINE_ID_RE.match(cleaned):
        raise ValueError(
            "Invalid machine_id format. Use 2-64 alphanumeric characters plus '.', '_', or '-'."
        )
    return cleaned


def utc_now() -> datetime:
    """Return a timezone-aware UTC timestamp."""
    return datetime.now(timezone.utc)


def new_id(prefix: str) -> str:
    """Generate a prefixed unique identifier."""
    return f"{prefix}-{uuid4().hex[:12]}"


class ScenarioType(str, Enum):
    """Supported machine simulation scenarios."""

    NORMAL = "normal"
    WARNING = "warning"
    CRITICAL = "critical"


class SeverityLevel(str, Enum):
    """Severity level for sensor readings and anomalies."""

    NORMAL = "normal"
    WARNING = "warning"
    CRITICAL = "critical"


class RiskLevel(str, Enum):
    """Equipment failure risk classification."""

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class ActionPriority(str, Enum):
    """Execution priority for recommended corrective actions."""

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class DecisionType(str, Enum):
    """Factory decision categories produced by the Decision Agent."""

    CONTINUE_MONITORING = "continue_monitoring"
    SCHEDULE_MAINTENANCE = "schedule_maintenance"
    THROTTLE_AND_INSPECT = "throttle_and_inspect"
    EMERGENCY_SHUTDOWN = "emergency_shutdown"


class ActionStatus(str, Enum):
    """Lifecycle status of an action execution record."""

    PENDING_APPROVAL = "pending_approval"
    EXECUTED = "executed"
    APPROVED_AND_EXECUTED = "approved_and_executed"
    REJECTED = "rejected"


class WorkflowExecutionStatus(str, Enum):
    """Status lifecycle for website-triggered n8n workflow executions."""

    SUBMITTED = "submitted"
    RUNNING = "running"
    COMPLETED = "completed"
    PENDING_APPROVAL = "pending_approval"
    REJECTED = "rejected"
    FAILED = "failed"


class WorkflowSyncStatus(str, Enum):
    """Synchronization state between website approval and a paused n8n Wait node."""

    UNLINKED = "unlinked"
    WAITING_FOR_APPROVAL = "waiting_for_approval"
    RESUMED_APPROVED = "resumed_approved"
    RESUMED_REJECTED = "resumed_rejected"
    ALREADY_RESUMED = "already_resumed"
    EXPIRED = "expired"
    SYNC_FAILED = "sync_failed"


class AIInsightStatus(str, Enum):
    """Execution status of the advisory NVIDIA Nemotron analysis."""

    SUCCESS = "success"
    SKIPPED_NORMAL = "skipped_normal"
    DISABLED = "disabled"
    MISSING_KEY = "missing_key"
    AUTH_ERROR = "auth_error"
    RATE_LIMITED = "rate_limited"
    TIMEOUT = "timeout"
    CONNECTION_ERROR = "connection_error"
    API_ERROR = "api_error"
    INVALID_RESPONSE = "invalid_response"


class AIInsight(BaseModel):
    """Advisory AI-generated failure explanation and preventive maintenance guidance.

    Strictly separate from deterministic rule-based risk scores and decisions.
    """

    model_config = ConfigDict(extra="forbid")

    insight_id: str = Field(default_factory=lambda: new_id("ai"))
    reading_id: str | None = None
    report_id: str | None = None
    assessment_id: str | None = None
    action_id: str | None = None
    machine_id: str | None = None
    source: str = Field(
        default="rule_based_fallback",
        description="'nvidia_nemotron' when AI succeeded, otherwise 'rule_based_fallback'.",
    )
    status: AIInsightStatus
    model: str | None = None
    available: bool = False
    failure_explanation: str = ""
    likely_causes: list[str] = Field(default_factory=list)
    preventive_recommendations: list[str] = Field(default_factory=list)
    confidence_note: str = ""
    latency_ms: float | None = Field(default=None, ge=0.0)
    token_usage: dict[str, int] | None = None
    error_summary: str | None = None
    timestamp: datetime = Field(default_factory=utc_now)


class AIInsightsListResponse(BaseModel):
    """Response schema for GET /ai-insights."""

    count: int
    machine_id: str | None = None
    status: str | None = None
    reading_id: str | None = None
    insights: list[AIInsight] = Field(default_factory=list)


class SensorReading(BaseModel):
    """Single machine telemetry reading."""

    model_config = ConfigDict(extra="forbid")

    reading_id: str = Field(default_factory=lambda: new_id("rdg"))
    machine_id: str = Field(min_length=1, max_length=64)
    timestamp: datetime = Field(default_factory=utc_now)
    temperature: float = Field(description="Machine temperature in degrees Celsius.")
    vibration: float = Field(ge=0.0, description="Vibration amplitude in mm/s.")
    rpm: float = Field(ge=0.0, description="Spindle/motor speed in RPM.")
    scenario: ScenarioType | None = Field(
        default=None,
        description="Optional scenario label when generated by the simulator.",
    )


class SensorAnomaly(BaseModel):
    """Structured detail for a single abnormal sensor metric."""

    model_config = ConfigDict(extra="forbid")

    metric: str
    value: float
    threshold: float
    unit: str
    direction: str = Field(description="'above' or 'below' the threshold.")
    deviation: float = Field(ge=0.0)
    severity: SeverityLevel
    message: str


class AnomalyReport(BaseModel):
    """Output of the Monitoring Agent for a sensor reading."""

    model_config = ConfigDict(extra="forbid")

    report_id: str = Field(default_factory=lambda: new_id("anm"))
    reading_id: str
    machine_id: str
    timestamp: datetime = Field(default_factory=utc_now)
    status: SeverityLevel
    has_anomaly: bool
    anomaly_count: int = Field(ge=0)
    anomalies: list[SensorAnomaly] = Field(default_factory=list)
    summary: str


class RiskAssessment(BaseModel):
    """Output of the Predictive Agent containing a rule-based risk score."""

    model_config = ConfigDict(extra="forbid")

    assessment_id: str = Field(default_factory=lambda: new_id("rsk"))
    reading_id: str
    report_id: str
    machine_id: str
    timestamp: datetime = Field(default_factory=utc_now)
    risk_score: float = Field(ge=0.0, le=100.0)
    risk_level: RiskLevel
    score_breakdown: dict[str, float] = Field(default_factory=dict)
    estimated_failure_window: str
    recommendations: list[str] = Field(default_factory=list)
    summary: str


class Decision(BaseModel):
    """Output of the Decision Agent evaluating factory business rules."""

    model_config = ConfigDict(extra="forbid")

    action_id: str = Field(default_factory=lambda: new_id("act"))
    reading_id: str
    report_id: str
    assessment_id: str
    machine_id: str
    timestamp: datetime = Field(default_factory=utc_now)
    decision_type: DecisionType
    recommended_action: str
    priority: ActionPriority
    requires_approval: bool
    auto_executable: bool
    matched_rules: list[str] = Field(default_factory=list)
    parameters: dict[str, Any] = Field(default_factory=dict)
    rationale: str


class ExecutionResult(BaseModel):
    """Record of an action execution, pending approval, or rejection."""

    model_config = ConfigDict(extra="forbid")

    execution_id: str = Field(default_factory=lambda: new_id("exe"))
    action_id: str
    machine_id: str
    decision_type: DecisionType
    recommended_action: str
    priority: ActionPriority
    requires_approval: bool
    status: ActionStatus
    executed: bool
    message: str
    reviewed_by: str | None = None
    review_note: str | None = None
    created_at: datetime = Field(default_factory=utc_now)
    reviewed_at: datetime | None = None
    executed_at: datetime | None = None
    trigger_id: str | None = None
    n8n_sync_status: WorkflowSyncStatus | None = None
    n8n_resumed: bool | None = None
    n8n_sync_message: str | None = None


class AuditLogEntry(BaseModel):
    """Chronological record of orchestration and human review events."""

    model_config = ConfigDict(extra="forbid")

    log_id: str = Field(default_factory=lambda: new_id("log"))
    event_type: str
    machine_id: str
    action_id: str | None = None
    details: dict[str, Any] = Field(default_factory=dict)
    timestamp: datetime = Field(default_factory=utc_now)


class OrchestrationResult(BaseModel):
    """Combined response returned by the Orchestration Agent pipeline."""

    model_config = ConfigDict(extra="forbid")

    run_id: str = Field(default_factory=lambda: new_id("run"))
    trigger_id: str | None = None
    reading: SensorReading
    anomaly_report: AnomalyReport
    risk_assessment: RiskAssessment
    decision: Decision
    execution: ExecutionResult
    ai_insight: AIInsight | None = Field(
        default=None,
        description="Optional advisory AI analysis from NVIDIA Nemotron (never overrides rule-based risk or approval gating).",
    )


class HealthResponse(BaseModel):
    """Response schema for GET /health."""

    status: str
    service: str
    version: str
    database_status: str
    timestamp: datetime = Field(default_factory=utc_now)


class SensorDataResponse(BaseModel):
    """Response schema for GET /machine/sensor-data."""

    machine_id: str | None = None
    count: int
    latest: SensorReading | None = None
    readings: list[SensorReading] = Field(default_factory=list)


class SimulateRequest(BaseModel):
    """Request schema for POST /machine/simulate."""

    model_config = ConfigDict(extra="forbid")

    machine_id: str = Field(default="CNC-MILL-01", min_length=1, max_length=64)
    scenario: ScenarioType = Field(default=ScenarioType.NORMAL)
    seed: int | None = Field(
        default=None,
        description="Optional RNG seed for reproducible simulated values.",
    )

    @field_validator("machine_id")
    @classmethod
    def check_machine_id(cls, value: str) -> str:
        return _validate_machine_id(value)


class SimulateResponse(BaseModel):
    """Response schema for POST /machine/simulate."""

    message: str
    reading: SensorReading


class SensorReadingInput(BaseModel):
    """Optional inline sensor values accepted by POST /agents/run."""

    model_config = ConfigDict(extra="forbid")

    temperature: float
    vibration: float = Field(ge=0.0)
    rpm: float = Field(ge=0.0)


class AgentRunRequest(BaseModel):
    """Request schema for POST /agents/run."""

    model_config = ConfigDict(extra="forbid")

    machine_id: str = Field(default="CNC-MILL-01", min_length=1, max_length=64)
    reading_id: str | None = None
    scenario: ScenarioType | None = None
    sensor_data: SensorReadingInput | None = None
    seed: int | None = None
    trigger_id: str | None = Field(
        default=None,
        max_length=64,
        description="Optional correlation ID forwarded from n8n / POST /workflow/trigger.",
    )
    include_ai_insights: bool | None = Field(
        default=None,
        description="Override default AI enrichment behavior (None runs automatically for warning/critical readings).",
    )

    @field_validator("machine_id")
    @classmethod
    def check_machine_id(cls, value: str) -> str:
        return _validate_machine_id(value)


class ActionReviewRequest(BaseModel):
    """Request schema for approving or rejecting a pending action."""

    model_config = ConfigDict(extra="forbid")

    reviewer: str = Field(default="operator", min_length=1, max_length=100)
    note: str = Field(default="", max_length=500)


class ErrorResponse(BaseModel):
    """Structured error response body."""

    error: str
    detail: str


class WorkflowTriggerRequest(BaseModel):
    """Request schema for POST /workflow/trigger."""

    model_config = ConfigDict(extra="forbid")

    machine_id: str = Field(default="CNC-MILL-01", min_length=1, max_length=64)
    scenario: ScenarioType = Field(default=ScenarioType.NORMAL)
    include_ai_insights: bool | None = Field(
        default=None,
        description="Optional advisory AI override forwarded to the n8n workflow payload.",
    )

    @field_validator("machine_id")
    @classmethod
    def check_machine_id(cls, value: str) -> str:
        return _validate_machine_id(value)


class WorkflowTriggerResult(BaseModel):
    """Structured result returned by POST /workflow/trigger and tracked in /workflow/status."""

    model_config = ConfigDict(extra="forbid")

    trigger_id: str = Field(default_factory=lambda: new_id("wf"))
    machine_id: str
    scenario: ScenarioType
    workflow_status: WorkflowExecutionStatus
    message: str
    timestamp: datetime = Field(default_factory=utc_now)
    completed_at: datetime | None = None
    http_status: int | None = None
    asynchronous: bool = False
    error_summary: str | None = None
    # Optional result details when returned by n8n or enriched from SQLite
    reading_id: str | None = None
    temperature: float | None = None
    vibration: float | None = None
    rpm: float | None = None
    anomaly_status: str | None = None
    risk_score: float | None = None
    risk_level: str | None = None
    decision_type: str | None = None
    action_id: str | None = None
    execution_status: str | None = None
    requires_approval: bool | None = None
    ai_status: str | None = None
    ai_available: bool | None = None


class WorkflowStatusResponse(BaseModel):
    """Response schema for GET /workflow/status (never exposes webhook URLs or tokens)."""

    model_config = ConfigDict(extra="forbid")

    automation_status: str
    n8n_reachable: bool
    webhook_configured: bool
    latest_trigger: WorkflowTriggerResult | None = None
    recent_triggers: list[WorkflowTriggerResult] = Field(default_factory=list)
    pending_waits: int = 0
    approval_syncs: list["WorkflowApprovalStatus"] = Field(default_factory=list)
    checked_at: datetime = Field(default_factory=utc_now)


class WorkflowWaitRegisterRequest(BaseModel):
    """Server-to-server payload posted by n8n right before entering its Wait node.

    The resume_url is stored strictly server-side in SQLite and is never exposed
    to the frontend or returned in any API response.
    """

    model_config = ConfigDict(extra="forbid")

    action_id: str = Field(min_length=1, max_length=64)
    resume_url: str = Field(min_length=8, max_length=2000)
    trigger_id: str | None = Field(default=None, max_length=64)
    execution_id: str | None = Field(default=None, max_length=128)


class WorkflowApprovalStatus(BaseModel):
    """Secret-free synchronization status for a correlated n8n Wait node."""

    model_config = ConfigDict(extra="forbid")

    action_id: str
    trigger_id: str | None = None
    execution_id: str | None = None
    has_resume_callback: bool = False
    workflow_sync_status: WorkflowSyncStatus
    decision: str | None = None
    last_http_status: int | None = None
    last_error: str | None = None
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)
    resumed_at: datetime | None = None


class WorkflowWaitRegisterResponse(BaseModel):
    """Secret-free confirmation returned by POST /workflow/register-wait."""

    model_config = ConfigDict(extra="forbid")

    registered: bool
    action_id: str
    trigger_id: str | None = None
    execution_id: str | None = None
    workflow_sync_status: WorkflowSyncStatus
    message: str
