"""FastAPI entrypoint for the Smart Factory Agentic AI Level 1 backend."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path
from typing import AsyncIterator

from fastapi import Body, FastAPI, HTTPException, Query, Request, status
from fastapi.responses import JSONResponse

from backend.agents.orchestration_agent import (
    ActionNotFoundError,
    InvalidActionStateError,
    OrchestrationAgent,
)
from backend.config import (
    APP_TITLE,
    APP_VERSION,
    DEFAULT_DB_PATH,
    load_n8n_config,
    load_nvidia_config,
)
from backend.database import Database
from backend.models import (
    ActionReviewRequest,
    AgentRunRequest,
    AIInsight,
    AIInsightsListResponse,
    AIInsightStatus,
    ExecutionResult,
    HealthResponse,
    OrchestrationResult,
    SensorDataResponse,
    SensorReading,
    SimulateRequest,
    SimulateResponse,
    WorkflowStatusResponse,
    WorkflowTriggerRequest,
    WorkflowTriggerResult,
    WorkflowWaitRegisterRequest,
    WorkflowWaitRegisterResponse,
)
from backend.services.n8n_service import (
    DuplicateWorkflowTriggerError,
    N8nWorkflowService,
    WaitRegistrationConflictError,
    WaitRegistrationError,
    WaitRegistrationNotFoundError,
    WaitRegistrationPendingError,
)
from backend.services.nvidia_service import NvidiaMaintenanceService
from backend.simulator.machine_simulator import MachineSimulator

logger = logging.getLogger(__name__)


def create_app(
    db_path: str | Path = DEFAULT_DB_PATH,
    nvidia_service: NvidiaMaintenanceService | None = None,
    n8n_service: N8nWorkflowService | None = None,
) -> FastAPI:
    """Create and configure the FastAPI application instance."""

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        application.state.db = Database(db_path=db_path)
        application.state.simulator = MachineSimulator()
        application.state.nvidia_service = (
            nvidia_service
            if nvidia_service is not None
            else NvidiaMaintenanceService(config=load_nvidia_config())
        )
        application.state.n8n_service = (
            n8n_service
            if n8n_service is not None
            else N8nWorkflowService(config=load_n8n_config(), db=application.state.db)
        )
        if application.state.n8n_service.db is None:
            application.state.n8n_service.db = application.state.db
        application.state.orchestrator = OrchestrationAgent(
            db=application.state.db,
            nvidia_service=application.state.nvidia_service,
        )
        yield

    application = FastAPI(
        title=APP_TITLE,
        version=APP_VERSION,
        description=(
            "Level 1 backend for Smart Factory Agentic AI featuring telemetry simulation, "
            "monitoring, predictive risk scoring, rule-based decisions, and human-in-the-loop "
            "approval orchestration."
        ),
        lifespan=lifespan,
    )

    @application.exception_handler(Exception)
    async def unhandled_exception_handler(
        _request: Request,
        exc: Exception,
    ) -> JSONResponse:
        logger.exception("Unhandled server error: %s", exc)
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={
                "error": "internal_server_error",
                "detail": "An unexpected error occurred while processing the request.",
            },
        )

    def _get_db(request: Request) -> Database:
        return request.app.state.db

    def _get_simulator(request: Request) -> MachineSimulator:
        return request.app.state.simulator

    def _get_orchestrator(request: Request) -> OrchestrationAgent:
        return request.app.state.orchestrator

    @application.get("/health", response_model=HealthResponse, tags=["system"])
    def health_check(request: Request) -> HealthResponse:
        """Check API and SQLite database health."""
        try:
            db_ok = _get_db(request).ping()
        except Exception as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=f"Database health check failed: {exc}",
            ) from exc

        return HealthResponse(
            status="ok" if db_ok else "degraded",
            service=APP_TITLE,
            version=APP_VERSION,
            database_status="connected" if db_ok else "unavailable",
        )

    @application.get(
        "/machine/sensor-data",
        response_model=SensorDataResponse,
        tags=["machine"],
    )
    def get_sensor_data(
        request: Request,
        machine_id: str | None = Query(default=None, description="Optional machine filter."),
        limit: int = Query(default=20, ge=1, le=500, description="Maximum readings to return."),
    ) -> SensorDataResponse:
        """Retrieve the latest stored sensor readings."""
        readings = _get_db(request).get_sensor_readings(machine_id=machine_id, limit=limit)
        return SensorDataResponse(
            machine_id=machine_id,
            count=len(readings),
            latest=readings[0] if readings else None,
            readings=readings,
        )

    @application.post(
        "/machine/simulate",
        response_model=SimulateResponse,
        status_code=status.HTTP_201_CREATED,
        tags=["machine"],
    )
    def simulate_machine(
        request: Request,
        payload: SimulateRequest | None = Body(default=None),
    ) -> SimulateResponse:
        """Generate a simulated machine sensor reading and store it in SQLite."""
        req = payload or SimulateRequest()
        try:
            reading = _get_simulator(request).generate_reading(
                scenario=req.scenario,
                machine_id=req.machine_id,
                seed=req.seed,
            )
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=str(exc),
            ) from exc

        _get_db(request).save_sensor_reading(reading)
        return SimulateResponse(
            message=f"Simulated '{req.scenario.value}' reading for {reading.machine_id}.",
            reading=reading,
        )

    @application.post(
        "/agents/run",
        response_model=OrchestrationResult,
        tags=["agents"],
    )
    def run_agents(
        request: Request,
        payload: AgentRunRequest | None = Body(default=None),
    ) -> OrchestrationResult:
        """Run the full multi-agent pipeline on an existing, inline, or simulated reading."""
        req = payload or AgentRunRequest()
        db = _get_db(request)
        simulator = _get_simulator(request)
        orchestrator = _get_orchestrator(request)

        sources_provided = sum(
            value is not None for value in (req.reading_id, req.sensor_data, req.scenario)
        )
        if sources_provided > 1:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Provide at most one of 'reading_id', 'sensor_data', or 'scenario'.",
            )

        if req.reading_id is not None:
            reading = db.get_sensor_reading(req.reading_id)
            if reading is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail=f"Sensor reading '{req.reading_id}' was not found.",
                )
            persist_reading = False
        elif req.sensor_data is not None:
            reading = SensorReading(
                machine_id=req.machine_id,
                temperature=req.sensor_data.temperature,
                vibration=req.sensor_data.vibration,
                rpm=req.sensor_data.rpm,
            )
            persist_reading = True
        elif req.scenario is not None:
            reading = simulator.generate_reading(
                scenario=req.scenario,
                machine_id=req.machine_id,
                seed=req.seed,
            )
            persist_reading = True
        else:
            latest = db.get_sensor_readings(machine_id=req.machine_id, limit=1)
            if not latest:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail=(
                        f"No sensor readings found for machine '{req.machine_id}'. "
                        "Simulate a reading first via POST /machine/simulate or pass "
                        "'scenario' or 'sensor_data'."
                    ),
                )
            reading = latest[0]
            persist_reading = False

        return orchestrator.run_pipeline(
            reading=reading,
            persist_reading=persist_reading,
            include_ai_insights=req.include_ai_insights,
            trigger_id=req.trigger_id,
        )

    @application.post(
        "/actions/{action_id}/approve",
        response_model=ExecutionResult,
        tags=["actions"],
    )
    def approve_action(
        action_id: str,
        request: Request,
        payload: ActionReviewRequest | None = Body(default=None),
    ) -> ExecutionResult:
        """Approve a pending critical action, record execution, and resume linked n8n Wait node."""
        review = payload or ActionReviewRequest()
        n8n_svc: N8nWorkflowService = request.app.state.n8n_service
        try:
            n8n_svc.ensure_ready_for_human_review(action_id)
            execution = _get_orchestrator(request).approve_action(
                action_id=action_id,
                reviewer=review.reviewer,
                note=review.note,
            )
        except ActionNotFoundError as exc:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=str(exc),
            ) from exc
        except (InvalidActionStateError, WaitRegistrationPendingError) as exc:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=str(exc),
            ) from exc

        return n8n_svc.resume_workflow_for_action(
            action_id=action_id,
            decision="approve",
            reviewer=review.reviewer,
            note=review.note,
            execution=execution,
        )

    @application.post(
        "/actions/{action_id}/reject",
        response_model=ExecutionResult,
        tags=["actions"],
    )
    def reject_action(
        action_id: str,
        request: Request,
        payload: ActionReviewRequest | None = Body(default=None),
    ) -> ExecutionResult:
        """Reject a pending critical action and resume linked n8n Wait node on rejection branch."""
        review = payload or ActionReviewRequest()
        n8n_svc: N8nWorkflowService = request.app.state.n8n_service
        try:
            n8n_svc.ensure_ready_for_human_review(action_id)
            execution = _get_orchestrator(request).reject_action(
                action_id=action_id,
                reviewer=review.reviewer,
                note=review.note,
            )
        except ActionNotFoundError as exc:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=str(exc),
            ) from exc
        except (InvalidActionStateError, WaitRegistrationPendingError) as exc:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=str(exc),
            ) from exc

        return n8n_svc.resume_workflow_for_action(
            action_id=action_id,
            decision="reject",
            reviewer=review.reviewer,
            note=review.note,
            execution=execution,
        )

    @application.get(
        "/ai-insights",
        response_model=AIInsightsListResponse,
        tags=["ai_insights"],
    )
    def list_ai_insights(
        request: Request,
        machine_id: str | None = Query(default=None, description="Optional machine ID filter."),
        insight_status: AIInsightStatus | None = Query(
            default=None,
            alias="status",
            description="Optional AI insight status filter.",
        ),
        reading_id: str | None = Query(default=None, description="Optional sensor reading ID filter."),
        limit: int = Query(default=50, ge=1, le=500, description="Maximum records to return."),
    ) -> AIInsightsListResponse:
        """Read-only endpoint returning historical NVIDIA Nemotron advisory insights."""
        status_value = insight_status.value if insight_status is not None else None
        insights = _get_db(request).get_ai_insights(
            machine_id=machine_id,
            status=status_value,
            reading_id=reading_id,
            limit=limit,
        )
        return AIInsightsListResponse(
            count=len(insights),
            machine_id=machine_id,
            status=status_value,
            reading_id=reading_id,
            insights=insights,
        )

    @application.get(
        "/ai-insights/{insight_id}",
        response_model=AIInsight,
        tags=["ai_insights"],
    )
    def get_ai_insight(
        insight_id: str,
        request: Request,
    ) -> AIInsight:
        """Read-only endpoint returning a single historical AI insight by ID."""
        insight = _get_db(request).get_ai_insight(insight_id)
        if insight is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"AI insight '{insight_id}' was not found.",
            )
        return insight

    @application.get(
        "/workflow/status",
        response_model=WorkflowStatusResponse,
        tags=["workflow"],
    )
    def get_workflow_status(request: Request) -> WorkflowStatusResponse:
        """Return n8n connectivity and recent workflow status without exposing secrets."""
        n8n_svc: N8nWorkflowService = request.app.state.n8n_service
        return n8n_svc.get_status()

    @application.post(
        "/workflow/trigger",
        response_model=WorkflowTriggerResult,
        tags=["workflow"],
    )
    def trigger_workflow(
        request: Request,
        payload: WorkflowTriggerRequest,
    ) -> WorkflowTriggerResult:
        """Validate scenario and trigger the configured existing n8n production webhook."""
        n8n_svc: N8nWorkflowService = request.app.state.n8n_service
        try:
            return n8n_svc.trigger_workflow(
                machine_id=payload.machine_id,
                scenario=payload.scenario,
                include_ai_insights=payload.include_ai_insights,
            )
        except DuplicateWorkflowTriggerError as exc:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=str(exc),
            ) from exc

    @application.post(
        "/workflow/register-wait",
        response_model=WorkflowWaitRegisterResponse,
        tags=["workflow"],
    )
    def register_workflow_wait(
        request: Request,
        payload: WorkflowWaitRegisterRequest,
    ) -> WorkflowWaitRegisterResponse:
        """Server-to-server callback used by n8n right before entering its Wait node.

        Stores resume_url strictly in SQLite; never returns or logs the secret URL.
        """
        n8n_svc: N8nWorkflowService = request.app.state.n8n_service
        if not n8n_svc.verify_callback_token(request.headers.get("X-Webhook-Token")):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid or missing webhook authentication token.",
            )
        try:
            return n8n_svc.register_wait_callback(
                action_id=payload.action_id,
                resume_url=payload.resume_url,
                trigger_id=payload.trigger_id,
                execution_id=payload.execution_id,
            )
        except WaitRegistrationNotFoundError as exc:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=str(exc),
            ) from exc
        except WaitRegistrationConflictError as exc:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=str(exc),
            ) from exc
        except WaitRegistrationError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=str(exc),
            ) from exc

    return application


app = create_app()
