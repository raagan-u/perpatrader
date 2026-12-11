from typing import Annotated

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel

from perpatrader.api.auth import Capability, Principal, require_capability
from perpatrader.api.dependencies import get_execution_service
from perpatrader.application.execution import ApprovalExecutionService, DeskSnapshot

router = APIRouter(prefix="/api/v1/desk", tags=["desk"])
ReadPrincipal = Annotated[Principal, Depends(require_capability(Capability.RUNS_READ))]
KillPrincipal = Annotated[Principal, Depends(require_capability(Capability.KILL_SWITCH_WRITE))]
ExecutionServiceDependency = Annotated[ApprovalExecutionService, Depends(get_execution_service)]


class KillSwitchRequest(BaseModel):
    active: bool


@router.get("", response_model=DeskSnapshot)
async def get_desk(
    principal: ReadPrincipal,
    service: ExecutionServiceDependency,
    request: Request,
) -> DeskSnapshot:
    return await service.store.desk(
        principal.actor_id, model_profile=request.app.state.settings.model_profile
    )


@router.put("/kill-switch", response_model=DeskSnapshot)
async def set_kill_switch(
    body: KillSwitchRequest,
    principal: KillPrincipal,
    service: ExecutionServiceDependency,
) -> DeskSnapshot:
    return await service.store.set_kill_switch(principal.actor_id, active=body.active)
