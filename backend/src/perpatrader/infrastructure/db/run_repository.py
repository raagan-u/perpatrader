from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from perpatrader.application.runs import CreateRunCommand, RunEventSnapshot, RunSnapshot
from perpatrader.infrastructure.db.models import AnalysisRun, AuditEvent, RunEvent


class SqlAlchemyRunRepository:
    """Persist run summaries and the durable events consumed by SSE and History."""
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def create(self, command: CreateRunCommand) -> RunSnapshot:
        """Create the run, initial event, and audit row in one transaction."""
        run = AnalysisRun(
            id=uuid4(),
            symbol=command.symbol,
            as_of=command.as_of,
            execution_network=command.execution_network,
            analysis_network=command.analysis_network,
            status="PENDING",
            proposal_disposition="NOT_CREATED",
            trader_brief=command.trader_brief,
            config_versions=command.config_versions,
            created_by=command.actor_id,
        )
        self.session.add(run)
        await self.session.flush()

        payload: dict[str, Any] = {
            "symbol": run.symbol,
            "as_of": run.as_of.isoformat(),
            "execution_network": run.execution_network,
            "analysis_network": run.analysis_network,
            "status": run.status,
        }
        self.session.add_all(
            [
                RunEvent(run_id=run.id, event_type="RUN_CREATED", payload=payload),
                AuditEvent(
                    actor_id=command.actor_id,
                    action="RUN_CREATED",
                    resource_type="analysis_run",
                    resource_id=str(run.id),
                    payload=payload,
                ),
            ]
        )
        await self.session.commit()
        await self.session.refresh(run)
        return self._snapshot(run)

    async def get(self, run_id: UUID) -> RunSnapshot | None:
        run = await self.session.get(AnalysisRun, run_id)
        return None if run is None else self._snapshot(run)

    async def list(self, *, limit: int) -> tuple[RunSnapshot, ...]:
        statement = select(AnalysisRun).order_by(AnalysisRun.created_at.desc()).limit(limit)
        runs = (await self.session.scalars(statement)).all()
        return tuple(self._snapshot(run) for run in runs)

    async def list_events(
        self, run_id: UUID, *, after_id: int, limit: int
    ) -> tuple[RunEventSnapshot, ...]:
        """Return ordered events after the SSE/history cursor."""
        statement = (
            select(RunEvent)
            .where(RunEvent.run_id == run_id, RunEvent.id > after_id)
            .order_by(RunEvent.id)
            .limit(limit)
        )
        events = (await self.session.scalars(statement)).all()
        return tuple(self._event_snapshot(event) for event in events)

    @staticmethod
    def _snapshot(run: AnalysisRun) -> RunSnapshot:
        return RunSnapshot(
            id=run.id,
            symbol=run.symbol,
            as_of=run.as_of,
            execution_network=run.execution_network,
            analysis_network=run.analysis_network,
            status=run.status,
            analysis_outcome=run.analysis_outcome,
            no_decision_reason=run.no_decision_reason,
            proposal_disposition=run.proposal_disposition,
            trader_brief=run.trader_brief,
            config_versions=run.config_versions,
            created_by=run.created_by,
            created_at=run.created_at,
        )

    @staticmethod
    def _event_snapshot(event: RunEvent) -> RunEventSnapshot:
        return RunEventSnapshot(
            id=event.id,
            run_id=event.run_id,
            event_type=event.event_type,
            payload=event.payload,
            created_at=event.created_at,
        )
