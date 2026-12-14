from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID, uuid4

import pytest

from perpatrader.application.preparation import PrepareRunService, RunPreparationSnapshot
from perpatrader.application.runs import RunSnapshot
from perpatrader.domain.decisions import NoDecisionReason, ReadinessReport
from perpatrader.domain.features import (
    CandleTrendFeature,
    CandleTrendStatus,
    CrowdingFeature,
    CrowdingStatus,
    SentimentFeature,
    SentimentStatus,
    VolatilityFeature,
    VolatilityStatus,
)
from perpatrader.domain.market import (
    BookLevel,
    CandleObservation,
    OrderBookObservation,
    PerpContextObservation,
    PointInTimeMarketData,
)

AS_OF = datetime(2026, 12, 11, 12, 0, tzinfo=UTC)


class FakeRuns:
    def __init__(self, run: RunSnapshot) -> None:
        self.run = run

    async def get(self, run_id: UUID) -> RunSnapshot | None:
        return self.run if run_id == self.run.id else None


class FakeMarket:
    def __init__(self, market: PointInTimeMarketData) -> None:
        self.market = market

    async def load_as_of(
        self, *, symbol: str, network: str, as_of: datetime
    ) -> PointInTimeMarketData:
        assert (symbol, network, as_of) == ("BTC", "MAINNET", AS_OF)
        return self.market


class CapturingWriter:
    def __init__(self) -> None:
        self.readiness: ReadinessReport | None = None

    async def persist(
        self,
        *,
        run: RunSnapshot,
        market: PointInTimeMarketData,
        readiness: ReadinessReport,
        crowding: CrowdingFeature | None,
        volatility: VolatilityFeature,
        trend: CandleTrendFeature,
        sentiment: SentimentFeature,
        actor_id: str,
    ) -> RunPreparationSnapshot:
        del market, actor_id
        self.readiness = readiness
        return RunPreparationSnapshot(
            run_id=run.id,
            as_of=run.as_of,
            status="EVIDENCE_READY" if readiness.ready else "NO_DECISION",
            readiness=readiness,
            crowding=crowding,
            volatility=volatility,
            trend=trend,
            sentiment=sentiment,
            evidence_ids=(),
        )


@pytest.mark.asyncio
async def test_prepare_run_accepts_fresh_critical_evidence() -> None:
    run = _run()
    writer = CapturingWriter()
    service = PrepareRunService(FakeRuns(run), FakeMarket(_market()), writer)

    prepared = await service.prepare(run.id, actor_id="trader")

    assert prepared is not None
    assert prepared.status == "EVIDENCE_READY"
    assert prepared.readiness.ready is True
    assert prepared.crowding is not None
    assert prepared.crowding.status is CrowdingStatus.INSUFFICIENT_FUNDING_HISTORY
    assert prepared.volatility.status is VolatilityStatus.AVAILABLE
    assert prepared.trend.status is CandleTrendStatus.INSUFFICIENT_HISTORY
    assert prepared.sentiment.status is SentimentStatus.UNAVAILABLE


@pytest.mark.asyncio
async def test_prepare_run_forces_no_decision_for_stale_mark() -> None:
    run = _run()
    market = _market(context_age=timedelta(minutes=1))
    service = PrepareRunService(FakeRuns(run), FakeMarket(market), CapturingWriter())

    prepared = await service.prepare(run.id, actor_id="trader")

    assert prepared is not None
    assert prepared.status == "NO_DECISION"
    assert prepared.readiness.no_decision_reason is NoDecisionReason.CRITICAL_DATA_STALE
    failed = {
        check.name for check in prepared.readiness.checks if not check.passed and check.critical
    }
    assert failed == {"mark_and_open_interest"}


def _run() -> RunSnapshot:
    return RunSnapshot(
        id=uuid4(),
        symbol="BTC",
        as_of=AS_OF,
        execution_network="PAPER",
        analysis_network="MAINNET",
        status="PENDING",
        analysis_outcome=None,
        no_decision_reason=None,
        proposal_disposition="NOT_CREATED",
        trader_brief={},
        config_versions={},
        created_by="trader",
        created_at=AS_OF,
    )


def _market(*, context_age: timedelta = timedelta(seconds=1)) -> PointInTimeMarketData:
    candles = tuple(_candle(index) for index in range(96))
    context_time = AS_OF - context_age
    context = PerpContextObservation(
        source_id="context",
        symbol="BTC",
        observed_at=context_time,
        available_at=context_time,
        ingested_at=context_time,
        mark_price=Decimal("100000"),
        oracle_price=Decimal("99999"),
        mid_price=Decimal("100000"),
        funding_rate=Decimal("0.00001"),
        open_interest=Decimal("100"),
        day_notional_volume=Decimal("1000000"),
    )
    return PointInTimeMarketData(
        source="HYPERLIQUID",
        network="MAINNET",
        symbol="BTC",
        as_of=AS_OF,
        candles=candles,
        forming_candle=CandleObservation(
            source_id="forming",
            symbol="BTC",
            interval="15m",
            open_time=AS_OF,
            close_time=AS_OF + timedelta(minutes=15),
            available_at=AS_OF,
            ingested_at=AS_OF,
            open=Decimal("100000"),
            high=Decimal("100100"),
            low=Decimal("99900"),
            close=Decimal("100050"),
            volume=Decimal("1"),
            trade_count=2,
            is_final=False,
        ),
        funding=(),
        context=context,
        oi_baseline=None,
        order_book=OrderBookObservation(
            source_id="book",
            symbol="BTC",
            observed_at=AS_OF,
            available_at=AS_OF,
            ingested_at=AS_OF,
            bids=(BookLevel(price=Decimal("99999"), size=Decimal("1"), order_count=1),),
            asks=(BookLevel(price=Decimal("100001"), size=Decimal("1"), order_count=1),),
        ),
    )


def _candle(index: int) -> CandleObservation:
    close_time = AS_OF - timedelta(minutes=15 * (95 - index))
    return CandleObservation(
        source_id=f"candle-{index}",
        symbol="BTC",
        interval="15m",
        open_time=close_time - timedelta(minutes=15),
        close_time=close_time,
        available_at=close_time,
        ingested_at=close_time,
        open=Decimal("100000"),
        high=Decimal("100100"),
        low=Decimal("99900"),
        close=Decimal("100050"),
        volume=Decimal("1"),
        trade_count=2,
        is_final=True,
    )
