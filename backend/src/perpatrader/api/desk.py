from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, model_validator
from sqlalchemy.ext.asyncio import AsyncSession

from perpatrader.api.auth import Capability, Principal, require_capability
from perpatrader.api.dependencies import get_execution_service, get_session
from perpatrader.application.execution import (
    ApprovalExecutionService,
    DeskSnapshot,
    ReconciliationResult,
    ReducePositionCommand,
    ReductionResult,
)
from perpatrader.domain.latency import LatencyReport
from perpatrader.infrastructure.db.latency_repository import SqlAlchemyLatencyReader
from perpatrader.infrastructure.db.outcome_repository import SqlAlchemyOutcomeStore

router = APIRouter(prefix="/api/v1/desk", tags=["desk"])
ReadPrincipal = Annotated[Principal, Depends(require_capability(Capability.RUNS_READ))]
KillPrincipal = Annotated[Principal, Depends(require_capability(Capability.KILL_SWITCH_WRITE))]
TradePrincipal = Annotated[Principal, Depends(require_capability(Capability.TRADES_APPROVE))]
ExecutionServiceDependency = Annotated[ApprovalExecutionService, Depends(get_execution_service)]


class KillSwitchRequest(BaseModel):
    active: bool
    flatten_positions: bool = False

    @model_validator(mode="after")
    def flatten_requires_activation(self) -> "KillSwitchRequest":
        if self.flatten_positions and not self.active:
            raise ValueError("flatten_positions requires active=true")
        return self


@router.get("", response_model=DeskSnapshot)
async def get_desk(
    principal: ReadPrincipal,
    service: ExecutionServiceDependency,
    request: Request,
) -> DeskSnapshot:
    """Return the selected venue ledger after its refresh or reconciliation work."""
    return await service.store.desk(
        principal.actor_id, model_profile=request.app.state.settings.active_model_profile
    )


@router.put("/kill-switch", response_model=DeskSnapshot)
async def set_kill_switch(
    body: KillSwitchRequest,
    principal: KillPrincipal,
    service: ExecutionServiceDependency,
) -> DeskSnapshot:
    """Block or re-arm exposure, optionally flattening through reduce-only orders."""
    return await service.set_kill_switch(
        principal.actor_id, active=body.active, flatten=body.flatten_positions
    )


@router.post("/positions/{symbol}/reduce", response_model=ReductionResult)
async def reduce_position(
    symbol: str,
    body: ReducePositionCommand,
    principal: TradePrincipal,
    service: ExecutionServiceDependency,
) -> ReductionResult:
    """Create, gate, and execute a trader-confirmed reduce-only position intent."""
    result = await service.reduce_position(symbol, body, actor_id=principal.actor_id)
    if result is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Position not found")
    return result


@router.get("/reconciliation", response_model=ReconciliationResult)
async def reconcile_paper_desk(
    principal: ReadPrincipal,
    service: ExecutionServiceDependency,
) -> ReconciliationResult:
    """Compare durable execution state with the active PAPER or TESTNET venue."""
    return await service.store.reconcile(principal.actor_id)


@router.get("/latency", response_model=LatencyReport)
async def order_latency(
    _principal: ReadPrincipal,
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> LatencyReport:
    """Report p50/p95 and a histogram of order latency for the active network only."""
    network = request.app.state.settings.execution_network
    return await SqlAlchemyLatencyReader(session).report(network)


@router.get("/outcomes")
async def decision_outcomes(
    _principal: ReadPrincipal,
    session: Annotated[AsyncSession, Depends(get_session)],
    symbol: str = "BTC",
) -> dict[str, object]:
    """Scored decision history exactly as the Portfolio Manager receives it."""
    return await SqlAlchemyOutcomeStore(session).past_results(symbol.upper(), datetime.now(UTC))
