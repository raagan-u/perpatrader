import os
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import delete, func, select

from perpatrader.domain.market import (
    BookLevel,
    CandleObservation,
    FearGreedObservation,
    FundingObservation,
    GlobalSentimentObservation,
    LiveMarketUpdate,
    MarketEvidenceBatch,
    OrderBookObservation,
    PerpContextObservation,
    SentimentEvidenceBatch,
)
from perpatrader.infrastructure.db.market_repository import SqlAlchemyMarketDataRepository
from perpatrader.infrastructure.db.models import (
    FormingCandleObservation,
    FundingRateObservation,
    MarketCandle,
    OrderBookSnapshot,
    PerpMarketSnapshot,
    SentimentObservationRecord,
)
from perpatrader.infrastructure.db.session import Database

pytestmark = [pytest.mark.asyncio, pytest.mark.integration]


async def test_store_market_batch_is_idempotent() -> None:
    database_url = os.getenv("TEST_DATABASE_URL")
    if database_url is None:
        pytest.skip("TEST_DATABASE_URL is not configured")

    batch = _batch()
    database = Database(database_url)
    try:
        async with database.session_factory() as session:
            repository = SqlAlchemyMarketDataRepository(session)
            await repository.store(batch)
            first_counts = await _row_counts(session)
            await repository.store(batch)
            second_counts = await _row_counts(session)
            point_in_time = await repository.load_as_of(
                symbol="TSTBTC", network="MAINNET", as_of=batch.collected_at
            )

            assert first_counts == second_counts == (1, 1, 1, 1, 1, 1, 1)
            assert [item.source_id for item in point_in_time.candles] == ["test:candle:final"]
            assert point_in_time.forming_candle is not None
            assert point_in_time.context is not None
            assert point_in_time.context.source_id == "test:context"
            assert point_in_time.fear_greed[0].value == 25
            assert point_in_time.global_sentiment is not None
            assert point_in_time.global_sentiment.btc_dominance == Decimal("58.2")
    finally:
        async with database.session_factory() as cleanup:
            for model in (
                MarketCandle,
                FormingCandleObservation,
                FundingRateObservation,
                PerpMarketSnapshot,
                OrderBookSnapshot,
                SentimentObservationRecord,
            ):
                await cleanup.execute(delete(model).where(model.source_id.like("test:%")))
            await cleanup.commit()
        await database.dispose()


async def test_store_live_market_update_is_idempotent() -> None:
    database_url = os.getenv("TEST_DATABASE_URL")
    if database_url is None:
        pytest.skip("TEST_DATABASE_URL is not configured")

    now = datetime(2026, 12, 13, 12, 0, tzinfo=UTC)
    update = LiveMarketUpdate(
        channel="activeAssetCtx",
        context=PerpContextObservation(
            source_id="test:live:context",
            symbol="TSTLIVE",
            observed_at=now,
            available_at=now,
            ingested_at=now,
            mark_price=Decimal("100001"),
            oracle_price=Decimal("100000"),
            mid_price=Decimal("100000.5"),
            funding_rate=Decimal("0.00001"),
            open_interest=Decimal("25000"),
            day_notional_volume=Decimal("123456789"),
        ),
    )
    database = Database(database_url)
    try:
        async with database.session_factory() as session:
            repository = SqlAlchemyMarketDataRepository(session)
            await repository.store_live(update)
            await repository.store_live(update)
            quote = await repository.latest_quote(symbol="TSTLIVE", network="MAINNET")

            assert await _count(session, PerpMarketSnapshot, "test:live:context") == 1
            assert quote is not None
            assert quote.mark_price == Decimal("100001")
            assert quote.available_at == now
    finally:
        async with database.session_factory() as cleanup:
            await cleanup.execute(
                delete(PerpMarketSnapshot).where(
                    PerpMarketSnapshot.source_id == "test:live:context"
                )
            )
            await cleanup.commit()
        await database.dispose()


async def _count(session: object, model: object, source_id: str) -> int:
    value = await session.scalar(  # type: ignore[attr-defined]
        select(func.count()).select_from(model).where(model.source_id == source_id)  # type: ignore[attr-defined]
    )
    return int(value or 0)


async def _row_counts(session: object) -> tuple[int, int, int, int, int, int, int]:
    return (
        await _count(session, MarketCandle, "test:candle:final"),
        await _count(session, FormingCandleObservation, "test:candle:forming"),
        await _count(session, FundingRateObservation, "test:funding"),
        await _count(session, PerpMarketSnapshot, "test:context"),
        await _count(session, OrderBookSnapshot, "test:book"),
        await _count(session, SentimentObservationRecord, "test:fear"),
        await _count(session, SentimentObservationRecord, "test:dominance"),
    )


def _batch() -> MarketEvidenceBatch:
    now = datetime(2026, 12, 11, 12, 0, tzinfo=UTC)
    shared_candle = {
        "symbol": "TSTBTC",
        "interval": "15m",
        "open": Decimal("99900"),
        "high": Decimal("100100"),
        "low": Decimal("99800"),
        "close": Decimal("100000"),
        "volume": Decimal("12.5"),
        "trade_count": 42,
        "ingested_at": now,
    }
    return MarketEvidenceBatch(
        source="HYPERLIQUID",
        network="MAINNET",
        symbol="TSTBTC",
        collected_at=now,
        candles=(
            CandleObservation(
                source_id="test:candle:final",
                open_time=now - timedelta(minutes=15),
                close_time=now,
                available_at=now,
                is_final=True,
                **shared_candle,
            ),
            CandleObservation(
                source_id="test:candle:forming",
                open_time=now,
                close_time=now + timedelta(minutes=15),
                available_at=now,
                is_final=False,
                **shared_candle,
            ),
        ),
        funding=(
            FundingObservation(
                source_id="test:funding",
                symbol="TSTBTC",
                event_time=now,
                available_at=now,
                ingested_at=now,
                rate=Decimal("0.00001"),
                premium=Decimal("0.00002"),
            ),
        ),
        context=PerpContextObservation(
            source_id="test:context",
            symbol="TSTBTC",
            observed_at=now,
            available_at=now,
            ingested_at=now,
            mark_price=Decimal("100001"),
            oracle_price=Decimal("99999"),
            mid_price=Decimal("100000"),
            funding_rate=Decimal("0.00001"),
            open_interest=Decimal("25000"),
            day_notional_volume=Decimal("123456789"),
        ),
        order_book=OrderBookObservation(
            source_id="test:book",
            symbol="TSTBTC",
            observed_at=now,
            available_at=now,
            ingested_at=now,
            bids=(BookLevel(price=Decimal("100000"), size=Decimal("1"), order_count=1),),
            asks=(BookLevel(price=Decimal("100001"), size=Decimal("1"), order_count=1),),
        ),
        sentiment=SentimentEvidenceBatch(
            source="COINMARKETCAP",
            collected_at=now,
            fear_greed=(
                FearGreedObservation(
                    source_id="test:fear",
                    observed_at=now,
                    available_at=now,
                    ingested_at=now,
                    value=25,
                    classification="Fear",
                ),
            ),
            global_metrics=GlobalSentimentObservation(
                source_id="test:dominance",
                observed_at=now,
                available_at=now,
                ingested_at=now,
                btc_dominance=Decimal("58.2"),
                btc_dominance_change_24h=Decimal("-0.2"),
                total_market_cap_usd=Decimal("3000000000000"),
            ),
        ),
    )


async def test_interrupted_backfill_resumes_without_duplicates_or_gaps_and_reads_as_of() -> None:
    database_url = os.getenv("TEST_DATABASE_URL")
    if database_url is None:
        pytest.skip("TEST_DATABASE_URL is not configured")

    base = _batch()
    start = datetime(2026, 12, 10, 0, 0, tzinfo=UTC)

    def series(count: int) -> MarketEvidenceBatch:
        candles = tuple(
            base.candles[0].model_copy(
                update={
                    "source_id": f"test:series:{index}",
                    "open_time": start + timedelta(minutes=15 * index),
                    "close_time": start + timedelta(minutes=15 * (index + 1)),
                    "available_at": start + timedelta(minutes=15 * (index + 1)),
                }
            )
            for index in range(count)
        )
        return base.model_copy(update={"candles": candles})

    database = Database(database_url)
    try:
        async with database.session_factory() as session:
            repository = SqlAlchemyMarketDataRepository(session)
            await repository.store(series(7))  # process killed midway through the backfill
            await repository.store(series(12))  # rerun covers the whole window again
            rows = (
                await session.scalars(
                    select(MarketCandle)
                    .where(MarketCandle.source_id.like("test:series:%"))
                    .order_by(MarketCandle.open_time)
                )
            ).all()
            assert len(rows) == 12
            assert all(
                earlier.close_time == later.open_time
                for earlier, later in zip(rows, rows[1:], strict=False)
            )

            as_of = start + timedelta(minutes=15 * 5)
            point_in_time = await repository.load_as_of(
                symbol="TSTBTC", network="MAINNET", as_of=as_of
            )
            series_candles = [
                c for c in point_in_time.candles if c.source_id.startswith("test:series:")
            ]
            assert series_candles
            assert all(c.available_at <= as_of for c in point_in_time.candles)
    finally:
        async with database.session_factory() as cleanup:
            for model in (
                MarketCandle,
                FormingCandleObservation,
                FundingRateObservation,
                PerpMarketSnapshot,
                OrderBookSnapshot,
                SentimentObservationRecord,
            ):
                await cleanup.execute(delete(model).where(model.source_id.like("test:%")))
            await cleanup.commit()
        await database.dispose()
