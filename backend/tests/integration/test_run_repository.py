import os
from datetime import UTC, datetime

import pytest
from sqlalchemy import delete, select

from perpatrader.application.runs import CreateRunCommand
from perpatrader.infrastructure.db.models import AnalysisRun, AuditEvent
from perpatrader.infrastructure.db.run_repository import SqlAlchemyRunRepository
from perpatrader.infrastructure.db.session import Database

pytestmark = [pytest.mark.asyncio, pytest.mark.integration]


async def test_create_run_is_audited_and_emits_durable_event() -> None:
    database_url = os.getenv("TEST_DATABASE_URL")
    if database_url is None:
        pytest.skip("TEST_DATABASE_URL is not configured")

    database = Database(database_url)
    run_id = None
    try:
        async with database.session_factory() as session:
            repository = SqlAlchemyRunRepository(session)
            run = await repository.create(
                CreateRunCommand(
                    symbol="BTC",
                    as_of=datetime(2026, 12, 11, 6, 0, tzinfo=UTC),
                    execution_network="PAPER",
                    analysis_network="MAINNET",
                    actor_id="integration-test",
                )
            )
            run_id = run.id
            events = await repository.list_events(run.id, after_id=0, limit=10)
            audit = await session.scalar(
                select(AuditEvent).where(
                    AuditEvent.resource_type == "analysis_run",
                    AuditEvent.resource_id == str(run.id),
                )
            )

            assert run.status == "PENDING"
            assert [event.event_type for event in events] == ["RUN_CREATED"]
            assert audit is not None
            assert audit.actor_id == "integration-test"
    finally:
        if run_id is not None:
            async with database.session_factory() as cleanup_session:
                await cleanup_session.execute(
                    delete(AuditEvent).where(
                        AuditEvent.resource_type == "analysis_run",
                        AuditEvent.resource_id == str(run_id),
                    )
                )
                await cleanup_session.execute(delete(AnalysisRun).where(AnalysisRun.id == run_id))
                await cleanup_session.commit()
        await database.dispose()
