import os
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import delete, select

from perpatrader.infrastructure.db import Database
from perpatrader.infrastructure.db.models import (
    AnalysisRun,
    DecisionOutcomeRecord,
    PerpMarketSnapshot,
)
from perpatrader.infrastructure.db.outcome_repository import SqlAlchemyOutcomeStore

pytestmark = pytest.mark.asyncio


def _run(symbol: str, outcome: str, as_of: datetime) -> AnalysisRun:
    return AnalysisRun(
        id=uuid4(),
        symbol=symbol,
        as_of=as_of,
        execution_network="PAPER",
        analysis_network="MAINNET",
        status="COMPLETED",
        analysis_outcome=outcome,
        proposal_disposition="NOT_CREATED",
        trader_brief={},
        config_versions={},
        created_by="outcome-test",
    )


def _snapshot(symbol: str, tag: str, observed_at: datetime, mark: str) -> PerpMarketSnapshot:
    return PerpMarketSnapshot(
        source_id=f"test:outcome:{symbol}:{tag}",
        source="HYPERLIQUID",
        network="MAINNET",
        symbol=symbol,
        observed_at=observed_at,
        available_at=observed_at,
        ingested_at=observed_at,
        mark_price=Decimal(mark),
        oracle_price=Decimal(mark),
        funding_rate=Decimal("0.00001"),
        open_interest=Decimal("100"),
        day_notional_volume=Decimal("1000000"),
    )


async def test_due_decisions_are_scored_once_from_stored_marks() -> None:
    database_url = os.getenv("TEST_DATABASE_URL")
    if database_url is None:
        pytest.skip("TEST_DATABASE_URL is not configured")
    now = datetime.now(UTC)
    as_of = now - timedelta(hours=30)
    long_symbol, quiet_symbol, ghost_symbol, young_symbol = "TSTLNG", "TSTQUT", "TSTGHO", "TSTYNG"
    long_run = _run(long_symbol, "LONG", as_of)
    quiet_run = _run(quiet_symbol, "NO_TRADE", as_of)
    ghost_run = _run(ghost_symbol, "SHORT", now - timedelta(hours=40))  # no marks stored at all
    young_run = _run(young_symbol, "LONG", now - timedelta(hours=2))  # horizon not reached
    horizon = as_of + timedelta(hours=24)
    database = Database(database_url)
    try:
        async with database.session_factory() as session:
            session.add_all([long_run, quiet_run, ghost_run, young_run])
            session.add_all(
                [
                    _snapshot(long_symbol, "entry", as_of - timedelta(minutes=1), "100"),
                    _snapshot(long_symbol, "mid", as_of + timedelta(hours=12), "100.5"),
                    _snapshot(long_symbol, "exit", horizon + timedelta(minutes=1), "101"),
                    _snapshot(quiet_symbol, "entry", as_of - timedelta(minutes=1), "100"),
                    _snapshot(quiet_symbol, "exit", horizon + timedelta(minutes=1), "100.05"),
                ]
            )
            await session.commit()

            store = SqlAlchemyOutcomeStore(session)
            assert await store.score_due(now) >= 3
            assert await store.score_due(now) == 0  # idempotent: never rescored

            records = {
                row.run_id: row
                for row in (
                    await session.scalars(
                        select(DecisionOutcomeRecord).where(
                            DecisionOutcomeRecord.run_id.in_(
                                [long_run.id, quiet_run.id, ghost_run.id, young_run.id]
                            )
                        )
                    )
                ).all()
            }
            long_row = records[long_run.id]
            assert long_row.label == "WIN"
            # +100 bps price, -11 bps costs, funding 24 x 0.00001 = 24 bps paid by the long
            assert long_row.gross_bps == Decimal("100.00")
            assert long_row.funding_bps == Decimal("2.40")
            assert long_row.net_bps == Decimal("86.60")
            assert long_row.funding_source == "live_snapshots"
            assert records[quiet_run.id].label == "ABSTAIN_CORRECT"
            assert records[ghost_run.id].label == "UNSCORABLE"
            assert young_run.id not in records

            summary = await store.past_results(long_symbol, now)
            assert summary["evaluator"] == "signal_outcome_v1"
            assert isinstance(summary["scored"], int) and summary["scored"] >= 2
    finally:
        async with database.session_factory() as cleanup:
            await cleanup.execute(
                delete(AnalysisRun).where(
                    AnalysisRun.id.in_([long_run.id, quiet_run.id, ghost_run.id, young_run.id])
                )
            )
            await cleanup.execute(
                delete(PerpMarketSnapshot).where(
                    PerpMarketSnapshot.source_id.like("test:outcome:%")
                )
            )
            await cleanup.commit()
        await database.dispose()
