from datetime import timedelta
from typing import Protocol
from uuid import UUID

from pydantic import AwareDatetime

from perpatrader.application.runs import RunRepository, RunSnapshot
from perpatrader.domain.common import DomainModel
from perpatrader.domain.decisions import (
    DataRequirement,
    DecisionReadinessPolicy,
    ReadinessReport,
)
from perpatrader.domain.features import (
    CandleTrendFeature,
    CrowdingFeature,
    SentimentFeature,
    VolatilityFeature,
    calculate_atr_feature,
    calculate_candle_trend_feature,
    calculate_crowding_score,
    calculate_sentiment_feature,
)
from perpatrader.domain.market import PointInTimeMarketData, PointInTimeMarketRepository


class RunPreparationSnapshot(DomainModel):
    run_id: UUID
    as_of: AwareDatetime
    status: str
    readiness: ReadinessReport
    crowding: CrowdingFeature | None
    volatility: VolatilityFeature
    trend: CandleTrendFeature
    sentiment: SentimentFeature
    evidence_ids: tuple[UUID, ...]


class RunPreparationWriter(Protocol):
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
    ) -> RunPreparationSnapshot: ...


class PrepareRunService:
    """Freeze point-in-time evidence and code features before any model is called."""

    def __init__(
        self,
        runs: RunRepository,
        market: PointInTimeMarketRepository,
        writer: RunPreparationWriter,
        readiness_policy: DecisionReadinessPolicy | None = None,
    ) -> None:
        self.runs = runs
        self.market = market
        self.writer = writer
        self.readiness_policy = readiness_policy or DecisionReadinessPolicy()

    async def prepare(self, run_id: UUID, *, actor_id: str) -> RunPreparationSnapshot | None:
        """Called by the prepare route; persist readiness or a fail-closed NO_DECISION."""
        run = await self.runs.get(run_id)
        if run is None:
            return None
        market = await self.market.load_as_of(
            symbol=run.symbol,
            network=run.analysis_network,
            as_of=run.as_of,
        )
        readiness = self.readiness_policy.evaluate(
            as_of=run.as_of,
            requirements=_requirements(market),
        )
        crowding = (
            calculate_crowding_score(
                as_of=run.as_of,
                current=market.context,
                funding_history=market.funding,
                oi_baseline=market.oi_baseline,
            )
            if market.context is not None
            else None
        )
        volatility = calculate_atr_feature(market.candles)
        trend = calculate_candle_trend_feature(market.candles)
        sentiment = calculate_sentiment_feature(
            symbol=run.symbol,
            fear_greed=market.fear_greed,
            global_metrics=market.global_sentiment,
        )
        return await self.writer.persist(
            run=run,
            market=market,
            readiness=readiness,
            crowding=crowding,
            volatility=volatility,
            trend=trend,
            sentiment=sentiment,
            actor_id=actor_id,
        )


def _requirements(market: PointInTimeMarketData) -> tuple[DataRequirement, ...]:
    latest_candle = market.candles[-1] if len(market.candles) >= 96 else None
    return (
        DataRequirement(
            name="mark_and_open_interest",
            critical=True,
            available_at=market.context.available_at if market.context else None,
            max_age=timedelta(seconds=30),
            source_id=market.context.source_id if market.context else None,
        ),
        DataRequirement(
            name="order_book",
            critical=True,
            available_at=market.order_book.available_at if market.order_book else None,
            max_age=timedelta(seconds=30),
            source_id=market.order_book.source_id if market.order_book else None,
        ),
        DataRequirement(
            name="completed_candle_coverage_24h",
            critical=True,
            available_at=latest_candle.available_at if latest_candle else None,
            max_age=timedelta(minutes=30),
            source_id=latest_candle.source_id if latest_candle else None,
        ),
        DataRequirement(
            name="forming_candle",
            critical=False,
            available_at=(market.forming_candle.available_at if market.forming_candle else None),
            max_age=timedelta(seconds=30),
            source_id=market.forming_candle.source_id if market.forming_candle else None,
        ),
        DataRequirement(
            name="fear_and_greed",
            critical=False,
            available_at=market.fear_greed[0].available_at if market.fear_greed else None,
            max_age=timedelta(hours=36),
            source_id=market.fear_greed[0].source_id if market.fear_greed else None,
        ),
        DataRequirement(
            name="btc_dominance",
            critical=False,
            available_at=(
                market.global_sentiment.available_at if market.global_sentiment else None
            ),
            max_age=timedelta(minutes=30),
            source_id=(market.global_sentiment.source_id if market.global_sentiment else None),
        ),
    )
