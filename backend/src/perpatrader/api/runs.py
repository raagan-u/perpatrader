import asyncio
import json
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, status
from fastapi.responses import StreamingResponse
from pydantic import AwareDatetime, Field, field_validator

from perpatrader.api.auth import Capability, Principal, require_capability
from perpatrader.api.dependencies import (
    get_agent_pipeline_service,
    get_execution_service,
    get_prepare_run_service,
    get_run_service,
)
from perpatrader.application.auto_approval import auto_approve
from perpatrader.application.execution import (
    ApprovalCommand,
    ApprovalExecutionService,
    ApprovalResult,
)
from perpatrader.application.model_provider import ModelProviderRequestError
from perpatrader.application.pipeline import (
    AgentPipelineService,
    PipelineBudgetExceeded,
    PipelineSnapshot,
)
from perpatrader.application.preparation import PrepareRunService, RunPreparationSnapshot
from perpatrader.application.runs import CreateRunCommand, RunEventSnapshot, RunService, RunSnapshot
from perpatrader.domain.common import DomainModel

router = APIRouter(prefix="/api/v1/runs", tags=["runs"])


class CreateRunRequest(DomainModel):
    symbol: str = Field(pattern=r"^[A-Za-z0-9]{2,12}$")
    as_of: AwareDatetime | None = None
    analysis_network: Literal["paper", "testnet", "mainnet"] = "mainnet"
    trader_brief: dict[str, object] = Field(default_factory=dict)

    @field_validator("symbol")
    @classmethod
    def normalize_symbol(cls, value: str) -> str:
        return value.upper()


RunServiceDependency = Annotated[RunService, Depends(get_run_service)]
PrepareRunServiceDependency = Annotated[PrepareRunService, Depends(get_prepare_run_service)]
AgentPipelineServiceDependency = Annotated[
    AgentPipelineService, Depends(get_agent_pipeline_service)
]
ExecutionServiceDependency = Annotated[ApprovalExecutionService, Depends(get_execution_service)]
ReadPrincipal = Annotated[Principal, Depends(require_capability(Capability.RUNS_READ))]
CreatePrincipal = Annotated[Principal, Depends(require_capability(Capability.RUNS_CREATE))]
ApprovePrincipal = Annotated[Principal, Depends(require_capability(Capability.TRADES_APPROVE))]


@router.post("", response_model=RunSnapshot, status_code=status.HTTP_201_CREATED)
async def create_run(
    body: CreateRunRequest,
    principal: CreatePrincipal,
    service: RunServiceDependency,
    request: Request,
) -> RunSnapshot:
    """Freeze run identity, clock, networks, and configuration for later stages."""
    settings = request.app.state.settings
    return await service.create(
        CreateRunCommand(
            symbol=body.symbol,
            as_of=body.as_of or datetime.now(UTC),
            execution_network=settings.execution_network.upper(),
            analysis_network=body.analysis_network.upper(),
            trader_brief=body.trader_brief,
            config_versions={
                "readiness": "decision-readiness-v1",
                "pipeline": "agent-pipeline-v2",
                "volatility": "atr-volatility-v1",
                "sizing": "risk-sizing-v1",
                "risk": "risk-limits-v1",
            },
            actor_id=principal.actor_id,
        )
    )


@router.get("", response_model=tuple[RunSnapshot, ...])
async def list_runs(
    _principal: ReadPrincipal,
    service: RunServiceDependency,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> tuple[RunSnapshot, ...]:
    return await service.list(limit=limit)


@router.post("/{run_id}/prepare", response_model=RunPreparationSnapshot)
async def prepare_run(
    run_id: UUID,
    principal: CreatePrincipal,
    service: PrepareRunServiceDependency,
) -> RunPreparationSnapshot:
    """Freeze eligible evidence and return readiness plus deterministic features."""
    prepared = await service.prepare(run_id, actor_id=principal.actor_id)
    if prepared is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Run not found")
    return prepared


@router.get("/{run_id}", response_model=RunSnapshot)
async def get_run(
    run_id: UUID, _principal: ReadPrincipal, service: RunServiceDependency
) -> RunSnapshot:
    run = await service.get(run_id)
    if run is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Run not found")
    return run


@router.post("/{run_id}/analyze", response_model=PipelineSnapshot)
async def analyze_run(
    run_id: UUID,
    principal: CreatePrincipal,
    service: AgentPipelineServiceDependency,
    execution: ExecutionServiceDependency,
    request: Request,
) -> PipelineSnapshot:
    """Run the bounded pipeline; in auto mode send a fresh proposal on through the same gate."""
    try:
        result = await service.execute(run_id, actor_id=principal.actor_id)
    except ModelProviderRequestError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail={
                "message": "The configured model provider rejected the analysis request.",
                "provider_status": exc.status_code,
                "provider_detail": exc.detail,
            },
        ) from exc
    except PipelineBudgetExceeded as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "message": "The analysis stopped at its configured model budget.",
                "code": "ANALYSIS_BUDGET_EXHAUSTED",
                "run_id": str(run_id),
            },
        ) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    if result is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Run not found")
    if request.app.state.settings.approval_mode == "auto" and result.intent is not None:
        await auto_approve(execution, run_id, requested_by=principal.actor_id)
    return result


@router.post("/{run_id}/approval", response_model=ApprovalResult)
async def decide_approval(
    run_id: UUID,
    body: ApprovalCommand,
    principal: ApprovePrincipal,
    service: ExecutionServiceDependency,
) -> ApprovalResult:
    """Record the trader decision and, when approved, gate then execute it."""
    try:
        result = await service.decide(run_id, body, actor_id=principal.actor_id)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    if result is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Approval ticket not found or no longer pending",
        )
    return result


@router.get("/{run_id}/events")
async def stream_run_events(
    run_id: UUID,
    request: Request,
    _principal: ReadPrincipal,
    service: RunServiceDependency,
    last_event_id: Annotated[int | None, Header(alias="Last-Event-ID", ge=0)] = None,
    follow: bool = True,
) -> StreamingResponse:
    """Replay durable run events after a cursor and optionally follow new ones."""
    if await service.get(run_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Run not found")

    async def event_stream() -> AsyncIterator[str]:
        cursor = last_event_id or 0
        idle_cycles = 0
        while True:
            events = await service.list_events(run_id, after_id=cursor)
            for event in events:
                cursor = event.id
                idle_cycles = 0
                yield _encode_event(event)
            if not follow or await request.is_disconnected():
                break
            idle_cycles += 1
            if idle_cycles >= 20:
                yield ": keep-alive\n\n"
                idle_cycles = 0
            await asyncio.sleep(0.5)

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


def _encode_event(event: RunEventSnapshot) -> str:
    data = json.dumps(event.model_dump(mode="json"), separators=(",", ":"))
    return f"id: {event.id}\nevent: {event.event_type}\ndata: {data}\n\n"
