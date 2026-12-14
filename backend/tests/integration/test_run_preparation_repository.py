import os
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import delete, func, select

from perpatrader.application.runs import CreateRunCommand
from perpatrader.domain.decisions import DataRequirement, DecisionReadinessPolicy
from perpatrader.domain.features import (
    CandleTrendDirection,
    CandleTrendFeature,
    CandleTrendStatus,
    CrowdingDirection,
    CrowdingFeature,
    CrowdingStatus,
    SentimentFeature,
    SentimentStatus,
    VolatilityFeature,
    VolatilityStatus,
)
from perpatrader.domain.market import (
    BookLevel,
    OrderBookObservation,
    PerpContextObservation,
    PointInTimeMarketData,
)
from perpatrader.infrastructure.db.models import (
    AnalysisRun,
    AuditEvent,
    EvidenceItem,
    ReadinessCheckRecord,
    RunFeatureRecord,
)
from perpatrader.infrastructure.db.preparation_repository import (
    SqlAlchemyRunPreparationWriter,
)
from perpatrader.infrastructure.db.run_repository import SqlAlchemyRunRepository
from perpatrader.infrastructure.db.session import Database

pytestmark = [pytest.mark.asyncio, pytest.mark.integration]


async def test_prepare_run_persists_evidence_readiness_and_feature_idempotently() -> None:
    database_url = os.getenv("TEST_DATABASE_URL")
    if database_url is None:
        pytest.skip("TEST_DATABASE_URL is not configured")

    now = datetime(2026, 12, 11, 12, 0, tzinfo=UTC)
    database = Database(database_url)
    run_id = None
    try:
        async with database.session_factory() as session:
            run = await SqlAlchemyRunRepository(session).create(
                CreateRunCommand(
                    symbol="BTC",
                    as_of=now,
                    execution_network="PAPER",
                    analysis_network="MAINNET",
                    actor_id="preparation-test",
                )
            )
            run_id = run.id
            readiness = DecisionReadinessPolicy().evaluate(
                as_of=now,
                requirements=(
                    DataRequirement(
                        name="mark",
                        critical=True,
                        available_at=now,
                        max_age=timedelta(seconds=30),
                        source_id="test:context",
                    ),
                ),
            )
            writer = SqlAlchemyRunPreparationWriter(session)
            market = _market(now)
            crowding = _crowding()
            volatility = _volatility()
            trend = _trend()
            sentiment = _sentiment()

            first = await writer.persist(
                run=run,
                market=market,
                readiness=readiness,
                crowding=crowding,
                volatility=volatility,
                trend=trend,
                sentiment=sentiment,
                actor_id="preparation-test",
            )
            second = await writer.persist(
                run=run,
                market=market,
                readiness=readiness,
                crowding=crowding,
                volatility=volatility,
                trend=trend,
                sentiment=sentiment,
                actor_id="preparation-test",
            )

            assert first.status == second.status == "EVIDENCE_READY"
            assert first.evidence_ids == second.evidence_ids
            assert await _count(session, EvidenceItem, run.id) == 2
            assert await _count(session, ReadinessCheckRecord, run.id) == 1
            assert await _count(session, RunFeatureRecord, run.id) == 4
    finally:
        if run_id is not None:
            async with database.session_factory() as cleanup:
                await cleanup.execute(
                    delete(AuditEvent).where(
                        AuditEvent.resource_type == "analysis_run",
                        AuditEvent.resource_id == str(run_id),
                    )
                )
                await cleanup.execute(delete(AnalysisRun).where(AnalysisRun.id == run_id))
                await cleanup.commit()
        await database.dispose()


async def _count(session: object, model: object, run_id: object) -> int:
    value = await session.scalar(  # type: ignore[attr-defined]
        select(func.count()).select_from(model).where(model.run_id == run_id)  # type: ignore[attr-defined]
    )
    return int(value or 0)


def _market(now: datetime) -> PointInTimeMarketData:
    context = PerpContextObservation(
        source_id="test:context",
        symbol="BTC",
        observed_at=now,
        available_at=now,
        ingested_at=now,
        mark_price=Decimal("100000"),
        oracle_price=Decimal("99999"),
        mid_price=Decimal("100000"),
        funding_rate=Decimal("0.00001"),
        open_interest=Decimal("100"),
        day_notional_volume=Decimal("1000000"),
    )
    book = OrderBookObservation(
        source_id="test:book",
        symbol="BTC",
        observed_at=now,
        available_at=now,
        ingested_at=now,
        bids=(BookLevel(price=Decimal("99999"), size=Decimal("1"), order_count=1),),
        asks=(BookLevel(price=Decimal("100001"), size=Decimal("1"), order_count=1),),
    )
    return PointInTimeMarketData(
        source="HYPERLIQUID",
        network="MAINNET",
        symbol="BTC",
        as_of=now,
        candles=(),
        forming_candle=None,
        funding=(),
        context=context,
        oi_baseline=None,
        order_book=book,
    )


def _crowding() -> CrowdingFeature:
    return CrowdingFeature(
        version="crowding-score-v1",
        status=CrowdingStatus.INSUFFICIENT_OI_HISTORY,
        direction=CrowdingDirection.CROWDED_LONGS,
        current_funding=Decimal("0.00001"),
        current_open_interest=Decimal("100"),
        current_context_source_id="test:context",
    )


def _volatility() -> VolatilityFeature:
    return VolatilityFeature(
        version="atr-volatility-v1",
        status=VolatilityStatus.AVAILABLE,
        period=14,
        interval="1h",
        atr=Decimal("200"),
        completed_bars=15,
        source_ids=("test:candle",),
    )


def _trend() -> CandleTrendFeature:
    return CandleTrendFeature(
        version="candle-trend-v1",
        status=CandleTrendStatus.AVAILABLE,
        interval="1h",
        direction=CandleTrendDirection.UP,
        strength=75,
        completed_bars=25,
        latest_close=Decimal("100000"),
        return_1h_pct=Decimal("0.1"),
        return_4h_pct=Decimal("0.4"),
        return_24h_pct=Decimal("1.2"),
        sma_fast=Decimal("99900"),
        sma_slow=Decimal("99500"),
        price_vs_sma_slow_pct=Decimal("0.5025"),
        source_ids=("test:candle",),
    )


def _sentiment() -> SentimentFeature:
    return SentimentFeature(
        status=SentimentStatus.PARTIAL,
        symbol="BTC",
        fear_greed_value=30,
        fear_greed_classification="Fear",
        source_ids=("test:fear",),
    )
