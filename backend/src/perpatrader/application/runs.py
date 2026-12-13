from typing import Protocol
from uuid import UUID

from pydantic import AwareDatetime, Field

from perpatrader.domain.common import DomainModel


class CreateRunCommand(DomainModel):
    symbol: str = Field(pattern=r"^[A-Z0-9]{2,12}$")
    as_of: AwareDatetime
    execution_network: str
    analysis_network: str
    trader_brief: dict[str, object] = Field(default_factory=dict)
    config_versions: dict[str, object] = Field(default_factory=dict)
    actor_id: str


class RunSnapshot(DomainModel):
    id: UUID
    symbol: str
    as_of: AwareDatetime
    execution_network: str
    analysis_network: str
    status: str
    analysis_outcome: str | None
    no_decision_reason: str | None
    proposal_disposition: str
    trader_brief: dict[str, object]
    config_versions: dict[str, object]
    created_by: str
    created_at: AwareDatetime


class RunEventSnapshot(DomainModel):
    id: int
    run_id: UUID
    event_type: str
    payload: dict[str, object]
    created_at: AwareDatetime


class RunRepository(Protocol):
    async def create(self, command: CreateRunCommand) -> RunSnapshot: ...

    async def get(self, run_id: UUID) -> RunSnapshot | None: ...

    async def list(self, *, limit: int) -> tuple[RunSnapshot, ...]: ...

    async def list_events(
        self, run_id: UUID, *, after_id: int, limit: int
    ) -> tuple[RunEventSnapshot, ...]: ...


class RunService:
    """Facade used by run routes and SSE over the persistence port."""
    def __init__(self, repository: RunRepository) -> None:
        self.repository = repository

    async def create(self, command: CreateRunCommand) -> RunSnapshot:
        return await self.repository.create(command)

    async def get(self, run_id: UUID) -> RunSnapshot | None:
        return await self.repository.get(run_id)

    async def list(self, *, limit: int = 50) -> tuple[RunSnapshot, ...]:
        return await self.repository.list(limit=limit)

    async def list_events(
        self, run_id: UUID, *, after_id: int = 0, limit: int = 100
    ) -> tuple[RunEventSnapshot, ...]:
        return await self.repository.list_events(run_id, after_id=after_id, limit=limit)
