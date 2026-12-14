from datetime import UTC, datetime, timedelta
from decimal import Decimal

from perpatrader.domain.features import (
    CandleTrendDirection,
    CandleTrendStatus,
    CrowdingDirection,
    CrowdingLabel,
    CrowdingStatus,
    DominanceInterpretation,
    SentimentStatus,
    VolatilityStatus,
    calculate_atr_feature,
    calculate_candle_trend_feature,
    calculate_crowding_score,
    calculate_sentiment_feature,
    calculate_sizing_plan,
)
from perpatrader.domain.market import (
    CandleObservation,
    FearGreedObservation,
    FundingObservation,
    GlobalSentimentObservation,
    PerpContextObservation,
)

AS_OF = datetime(2026, 12, 11, 12, 0, tzinfo=UTC)


def test_sentiment_context_is_symbol_aware_and_deterministic() -> None:
    history = tuple(
        FearGreedObservation(
            source_id=f"fear-{index}",
            observed_at=AS_OF - timedelta(days=index),
            available_at=AS_OF,
            ingested_at=AS_OF,
            value=30 - index,
            classification="Fear",
        )
        for index in range(8)
    )
    global_metrics = GlobalSentimentObservation(
        source_id="dominance",
        observed_at=AS_OF,
        available_at=AS_OF,
        ingested_at=AS_OF,
        btc_dominance=Decimal("58"),
        btc_dominance_change_24h=Decimal("0.5"),
        total_market_cap_usd=Decimal("3000000000000"),
    )

    btc = calculate_sentiment_feature(
        symbol="BTC", fear_greed=history, global_metrics=global_metrics
    )
    eth = calculate_sentiment_feature(
        symbol="ETH", fear_greed=history, global_metrics=global_metrics
    )

    assert btc.status is SentimentStatus.AVAILABLE
    assert btc.fear_greed_change_1d == 1
    assert btc.fear_greed_change_7d == 7
    assert btc.dominance_interpretation is DominanceInterpretation.BTC_LEADERSHIP_STRENGTHENING
    assert eth.dominance_interpretation is DominanceInterpretation.ALT_PARTICIPATION_WEAKENING


def test_sentiment_context_reports_missing_data_without_guessing() -> None:
    feature = calculate_sentiment_feature(symbol="SOL", fear_greed=(), global_metrics=None)

    assert feature.status is SentimentStatus.UNAVAILABLE
    assert feature.fear_greed_value is None
    assert feature.dominance_interpretation is None


def test_extreme_positive_funding_and_rising_oi_scores_crowded_longs() -> None:
    history = _funding_history(current=Decimal("0.001"), ordinary=Decimal("0.00001"))

    feature = calculate_crowding_score(
        as_of=AS_OF,
        current=_context("current", Decimal("0.001"), Decimal("110"), AS_OF),
        funding_history=history,
        oi_baseline=_context(
            "baseline", Decimal("0.00001"), Decimal("100"), AS_OF - timedelta(hours=24)
        ),
    )

    assert feature.status is CrowdingStatus.AVAILABLE
    assert feature.direction is CrowdingDirection.CROWDED_LONGS
    assert feature.score == 100
    assert feature.label is CrowdingLabel.EXTREME
    assert feature.oi_change_24h == Decimal("0.1")


def test_negative_funding_marks_shorts_as_the_crowded_side() -> None:
    history = _funding_history(current=Decimal("-0.001"), ordinary=Decimal("0.00001"))

    feature = calculate_crowding_score(
        as_of=AS_OF,
        current=_context("current", Decimal("-0.001"), Decimal("110"), AS_OF),
        funding_history=history,
        oi_baseline=_context(
            "baseline", Decimal("-0.00001"), Decimal("100"), AS_OF - timedelta(hours=24)
        ),
    )

    assert feature.direction is CrowdingDirection.CROWDED_SHORTS
    assert feature.score == 100


def test_missing_oi_baseline_is_unavailable_not_zero() -> None:
    history = _funding_history(current=Decimal("0.001"), ordinary=Decimal("0.00001"))

    feature = calculate_crowding_score(
        as_of=AS_OF,
        current=_context("current", Decimal("0.001"), Decimal("110"), AS_OF),
        funding_history=history,
        oi_baseline=None,
    )

    assert feature.status is CrowdingStatus.INSUFFICIENT_OI_HISTORY
    assert feature.score is None
    assert feature.label is None


def test_midrank_prevents_tied_baseline_values_from_looking_extreme() -> None:
    history = _funding_history(current=Decimal("0.00001"), ordinary=Decimal("0.00001"))

    feature = calculate_crowding_score(
        as_of=AS_OF,
        current=_context("current", Decimal("0.00001"), Decimal("110"), AS_OF),
        funding_history=history,
        oi_baseline=_context(
            "baseline", Decimal("0.00001"), Decimal("100"), AS_OF - timedelta(hours=24)
        ),
    )

    assert feature.funding_percentile == Decimal("0.5")
    assert feature.funding_component == 0
    assert feature.score == 0
    assert feature.label is CrowdingLabel.NORMAL


def test_atr_uses_only_complete_utc_hour_groups() -> None:
    candles = tuple(_atr_candle(index) for index in range(60))

    feature = calculate_atr_feature(candles)

    assert feature.status is VolatilityStatus.AVAILABLE
    assert feature.completed_bars == 15
    assert feature.atr == Decimal("200")
    assert len(feature.source_ids) == 60


def test_atr_reports_insufficient_history_instead_of_guessing() -> None:
    feature = calculate_atr_feature(tuple(_atr_candle(index) for index in range(52)))

    assert feature.status is VolatilityStatus.INSUFFICIENT_HISTORY
    assert feature.atr is None


def test_candle_trend_summarizes_completed_multi_horizon_momentum() -> None:
    feature = calculate_candle_trend_feature(tuple(_trend_candle(index) for index in range(100)))

    assert feature.status is CandleTrendStatus.AVAILABLE
    assert feature.direction is CandleTrendDirection.UP
    assert feature.strength == 100
    assert feature.completed_bars == 25
    assert feature.return_1h_pct is not None and feature.return_1h_pct > 0
    assert feature.return_4h_pct is not None and feature.return_4h_pct > 0
    assert feature.return_24h_pct is not None and feature.return_24h_pct > 0
    assert feature.sma_fast is not None
    assert feature.sma_slow is not None
    assert feature.sma_fast > feature.sma_slow
    assert len(feature.source_ids) == 100


def test_candle_trend_reports_insufficient_history_without_guessing() -> None:
    feature = calculate_candle_trend_feature(tuple(_trend_candle(index) for index in range(96)))

    assert feature.status is CandleTrendStatus.INSUFFICIENT_HISTORY
    assert feature.direction is None


def test_sizing_caps_notional_and_builds_two_r_long_geometry() -> None:
    plan = calculate_sizing_plan(
        direction="LONG",
        entry_price=Decimal("100000"),
        equity=Decimal("100000"),
        atr=Decimal("200"),
        hourly_funding_rate=Decimal("0.00001"),
    )

    assert plan.risk_budget == Decimal("500.000")
    assert plan.stop_distance == Decimal("300.0")
    assert plan.cost_rate == Decimal("0.00144")
    assert plan.notional == Decimal("5000.00")
    assert plan.stop_loss == Decimal("99700.0")
    assert plan.take_profit == Decimal("100600.0")


def test_sizing_short_geometry_and_cost_floor_are_deterministic() -> None:
    plan = calculate_sizing_plan(
        direction="SHORT",
        entry_price=Decimal("100"),
        equity=Decimal("1000"),
        atr=Decimal("0.01"),
        hourly_funding_rate=Decimal("0.001"),
    )

    assert plan.stop_distance == Decimal("2.52000")
    assert plan.stop_loss == Decimal("102.52000")
    assert plan.take_profit == Decimal("94.96000")


def _funding_history(*, current: Decimal, ordinary: Decimal) -> tuple[FundingObservation, ...]:
    rows = []
    for index in range(720):
        event_time = AS_OF - timedelta(hours=719 - index)
        rate = current if index == 719 else ordinary
        rows.append(
            FundingObservation(
                source_id=f"funding-{index}",
                symbol="BTC",
                event_time=event_time,
                available_at=event_time,
                ingested_at=AS_OF,
                rate=rate,
                premium=Decimal(0),
            )
        )
    return tuple(rows)


def _context(
    source_id: str,
    funding: Decimal,
    oi: Decimal,
    observed_at: datetime,
) -> PerpContextObservation:
    return PerpContextObservation(
        source_id=source_id,
        symbol="BTC",
        observed_at=observed_at,
        available_at=observed_at,
        ingested_at=AS_OF,
        mark_price=Decimal("100000"),
        oracle_price=Decimal("99999"),
        mid_price=Decimal("100000"),
        funding_rate=funding,
        open_interest=oi,
        day_notional_volume=Decimal("100000000"),
    )


def _atr_candle(index: int) -> CandleObservation:
    open_time = AS_OF - timedelta(hours=15) + timedelta(minutes=15 * index)
    return CandleObservation(
        source_id=f"atr-{index}",
        symbol="BTC",
        interval="15m",
        open_time=open_time,
        close_time=open_time + timedelta(minutes=15),
        available_at=open_time + timedelta(minutes=15),
        ingested_at=AS_OF,
        open=Decimal("100000"),
        high=Decimal("100100"),
        low=Decimal("99900"),
        close=Decimal("100000"),
        volume=Decimal("1"),
        trade_count=1,
        is_final=True,
    )


def _trend_candle(index: int) -> CandleObservation:
    open_time = AS_OF - timedelta(hours=25) + timedelta(minutes=15 * index)
    close = Decimal("10000") + Decimal(index)
    return CandleObservation(
        source_id=f"trend-{index}",
        symbol="BTC",
        interval="15m",
        open_time=open_time,
        close_time=open_time + timedelta(minutes=15),
        available_at=open_time + timedelta(minutes=15),
        ingested_at=AS_OF,
        open=close - Decimal(1),
        high=close + Decimal(2),
        low=close - Decimal(2),
        close=close,
        volume=Decimal("1"),
        trade_count=1,
        is_final=True,
    )
