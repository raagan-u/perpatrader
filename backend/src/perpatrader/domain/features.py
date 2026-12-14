from datetime import datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from enum import StrEnum

from pydantic import AwareDatetime, Field

from perpatrader.domain.common import DomainModel, ensure_utc
from perpatrader.domain.market import (
    CandleObservation,
    FearGreedObservation,
    FundingObservation,
    GlobalSentimentObservation,
    PerpContextObservation,
)


class CrowdingStatus(StrEnum):
    AVAILABLE = "AVAILABLE"
    INSUFFICIENT_FUNDING_HISTORY = "INSUFFICIENT_FUNDING_HISTORY"
    INSUFFICIENT_OI_HISTORY = "INSUFFICIENT_OI_HISTORY"
    INVALID_OPEN_INTEREST = "INVALID_OPEN_INTEREST"


class CrowdingDirection(StrEnum):
    CROWDED_LONGS = "CROWDED_LONGS"
    CROWDED_SHORTS = "CROWDED_SHORTS"
    NEUTRAL = "NEUTRAL"


class CrowdingLabel(StrEnum):
    NORMAL = "NORMAL"
    ELEVATED = "ELEVATED"
    HIGH = "HIGH"
    EXTREME = "EXTREME"


class VolatilityStatus(StrEnum):
    AVAILABLE = "AVAILABLE"
    INSUFFICIENT_HISTORY = "INSUFFICIENT_HISTORY"


class CandleTrendStatus(StrEnum):
    AVAILABLE = "AVAILABLE"
    INSUFFICIENT_HISTORY = "INSUFFICIENT_HISTORY"


class CandleTrendDirection(StrEnum):
    UP = "UP"
    DOWN = "DOWN"
    FLAT = "FLAT"


class SentimentStatus(StrEnum):
    AVAILABLE = "AVAILABLE"
    PARTIAL = "PARTIAL"
    UNAVAILABLE = "UNAVAILABLE"


class DominanceInterpretation(StrEnum):
    BTC_LEADERSHIP_STRENGTHENING = "BTC_LEADERSHIP_STRENGTHENING"
    BTC_LEADERSHIP_WEAKENING = "BTC_LEADERSHIP_WEAKENING"
    BTC_LEADERSHIP_STABLE = "BTC_LEADERSHIP_STABLE"
    ALT_PARTICIPATION_WEAKENING = "ALT_PARTICIPATION_WEAKENING"
    ALT_PARTICIPATION_BROADENING = "ALT_PARTICIPATION_BROADENING"
    ALT_PARTICIPATION_STABLE = "ALT_PARTICIPATION_STABLE"


class SentimentFeature(DomainModel):
    version: str = "sentiment-context-v1"
    status: SentimentStatus
    symbol: str
    fear_greed_value: int | None = Field(default=None, ge=0, le=100)
    fear_greed_classification: str | None = None
    fear_greed_change_1d: int | None = None
    fear_greed_change_7d: int | None = None
    btc_dominance: Decimal | None = Field(default=None, ge=0, le=100)
    btc_dominance_change_24h: Decimal | None = None
    dominance_interpretation: DominanceInterpretation | None = None
    source_ids: tuple[str, ...] = ()


class VolatilityConfig(DomainModel):
    version: str = "atr-volatility-v1"
    period: int = Field(default=14, ge=2, le=100)
    source_interval: str = "15m"
    target_interval: str = "1h"


class VolatilityFeature(DomainModel):
    version: str
    status: VolatilityStatus
    period: int
    interval: str
    atr: Decimal | None = Field(default=None, gt=0)
    completed_bars: int = Field(ge=0)
    source_ids: tuple[str, ...] = ()


class CandleTrendConfig(DomainModel):
    version: str = "candle-trend-v1"
    source_interval: str = "15m"
    target_interval: str = "1h"
    fast_period: int = Field(default=6, ge=2)
    slow_period: int = Field(default=24, ge=4)
    momentum_period: int = Field(default=4, ge=2)


class CandleTrendFeature(DomainModel):
    version: str
    status: CandleTrendStatus
    interval: str
    direction: CandleTrendDirection | None = None
    strength: int | None = Field(default=None, ge=0, le=100)
    completed_bars: int = Field(ge=0)
    latest_close: Decimal | None = Field(default=None, gt=0)
    return_1h_pct: Decimal | None = None
    return_4h_pct: Decimal | None = None
    return_24h_pct: Decimal | None = None
    sma_fast: Decimal | None = Field(default=None, gt=0)
    sma_slow: Decimal | None = Field(default=None, gt=0)
    price_vs_sma_slow_pct: Decimal | None = None
    source_ids: tuple[str, ...] = ()


class SizingConfig(DomainModel):
    version: str = "risk-sizing-v1"
    equity_risk_fraction: Decimal = Field(default=Decimal("0.005"), gt=0, le=Decimal("0.05"))
    atr_stop_multiple: Decimal = Field(default=Decimal("1.5"), gt=0)
    reward_multiple: Decimal = Field(default=Decimal("2"), gt=0)
    round_trip_fee_rate: Decimal = Field(default=Decimal("0.00070"), ge=0)
    slippage_rate: Decimal = Field(default=Decimal("0.00050"), ge=0)
    funding_horizon_hours: int = Field(default=24, ge=1, le=168)
    maximum_notional: Decimal = Field(default=Decimal("5000"), gt=0)
    leverage: int = Field(default=2, ge=1, le=3)


class SizingPlan(DomainModel):
    version: str
    equity: Decimal = Field(gt=0)
    risk_budget: Decimal = Field(gt=0)
    atr: Decimal = Field(gt=0)
    stop_distance: Decimal = Field(gt=0)
    cost_rate: Decimal = Field(ge=0)
    risk_rate: Decimal = Field(gt=0)
    notional: Decimal = Field(gt=0)
    leverage: int = Field(ge=1)
    stop_loss: Decimal = Field(gt=0)
    take_profit: Decimal = Field(gt=0)


class CrowdingConfig(DomainModel):
    version: str = "crowding-score-v1"
    lookback: timedelta = timedelta(days=30)
    minimum_coverage: timedelta = timedelta(days=29)
    minimum_observations: int = Field(default=500, ge=1)
    minimum_absolute_funding: Decimal = Field(default=Decimal("0.00001"), ge=0)
    percentile_floor: Decimal = Field(default=Decimal("0.80"), ge=0, lt=1)
    oi_change_ceiling: Decimal = Field(default=Decimal("0.10"), gt=0)
    oi_baseline_tolerance: timedelta = timedelta(hours=1)


class CrowdingFeature(DomainModel):
    version: str
    status: CrowdingStatus
    direction: CrowdingDirection
    score: int | None = Field(default=None, ge=0, le=100)
    label: CrowdingLabel | None = None
    funding_percentile: Decimal | None = None
    funding_component: Decimal | None = None
    oi_change_24h: Decimal | None = None
    oi_component: Decimal | None = None
    current_funding: Decimal
    current_open_interest: Decimal
    baseline_open_interest: Decimal | None = None
    funding_source_ids: tuple[str, ...] = ()
    current_context_source_id: str
    baseline_context_source_id: str | None = None


def calculate_sentiment_feature(
    *,
    symbol: str,
    fear_greed: tuple[FearGreedObservation, ...],
    global_metrics: GlobalSentimentObservation | None,
) -> SentimentFeature:
    """Turn public mood and BTC share into context, never a standalone trade signal."""
    history = sorted(fear_greed, key=lambda item: item.observed_at, reverse=True)
    current = history[0] if history else None
    has_fear = current is not None
    has_dominance = global_metrics is not None
    status = (
        SentimentStatus.AVAILABLE
        if has_fear and has_dominance
        else SentimentStatus.PARTIAL
        if has_fear or has_dominance
        else SentimentStatus.UNAVAILABLE
    )
    change_24h = global_metrics.btc_dominance_change_24h if global_metrics else None
    fear_change_1d = history[0].value - history[1].value if len(history) >= 2 else None
    fear_change_7d = history[0].value - history[7].value if len(history) >= 8 else None
    return SentimentFeature(
        status=status,
        symbol=symbol,
        fear_greed_value=current.value if current else None,
        fear_greed_classification=current.classification if current else None,
        fear_greed_change_1d=fear_change_1d,
        fear_greed_change_7d=fear_change_7d,
        btc_dominance=global_metrics.btc_dominance if global_metrics else None,
        btc_dominance_change_24h=change_24h,
        dominance_interpretation=_dominance_interpretation(symbol, change_24h),
        source_ids=tuple(item.source_id for item in history)
        + ((global_metrics.source_id,) if global_metrics else ()),
    )


def _dominance_interpretation(
    symbol: str, change_24h: Decimal | None
) -> DominanceInterpretation | None:
    if change_24h is None:
        return None
    is_btc = symbol.upper() == "BTC"
    if change_24h > 0:
        return (
            DominanceInterpretation.BTC_LEADERSHIP_STRENGTHENING
            if is_btc
            else DominanceInterpretation.ALT_PARTICIPATION_WEAKENING
        )
    if change_24h < 0:
        return (
            DominanceInterpretation.BTC_LEADERSHIP_WEAKENING
            if is_btc
            else DominanceInterpretation.ALT_PARTICIPATION_BROADENING
        )
    return (
        DominanceInterpretation.BTC_LEADERSHIP_STABLE
        if is_btc
        else DominanceInterpretation.ALT_PARTICIPATION_STABLE
    )


def calculate_crowding_score(
    *,
    as_of: AwareDatetime,
    current: PerpContextObservation,
    funding_history: tuple[FundingObservation, ...],
    oi_baseline: PerpContextObservation | None,
    config: CrowdingConfig | None = None,
) -> CrowdingFeature:
    """Score funding percentile plus OI change for preparation to persist per run."""
    resolved = config or CrowdingConfig()
    as_of_utc = ensure_utc(as_of)
    current_rate = current.funding_rate
    direction = _direction(current_rate)
    eligible_funding = tuple(
        item
        for item in funding_history
        if as_of_utc - resolved.lookback <= ensure_utc(item.event_time) <= as_of_utc
        and ensure_utc(item.available_at) <= as_of_utc
    )
    funding_ids = tuple(item.source_id for item in eligible_funding)

    if (
        len(eligible_funding) < resolved.minimum_observations
        or not eligible_funding
        or as_of_utc - min(ensure_utc(item.event_time) for item in eligible_funding)
        < resolved.minimum_coverage
    ):
        return _unavailable(
            resolved,
            CrowdingStatus.INSUFFICIENT_FUNDING_HISTORY,
            direction,
            current,
            funding_ids,
            oi_baseline,
        )

    if oi_baseline is None or not _valid_baseline_time(
        as_of_utc, oi_baseline, resolved.oi_baseline_tolerance
    ):
        return _unavailable(
            resolved,
            CrowdingStatus.INSUFFICIENT_OI_HISTORY,
            direction,
            current,
            funding_ids,
            oi_baseline,
        )

    if current.open_interest <= 0 or oi_baseline.open_interest <= 0:
        return _unavailable(
            resolved,
            CrowdingStatus.INVALID_OPEN_INTEREST,
            direction,
            current,
            funding_ids,
            oi_baseline,
        )

    absolute_rate = abs(current_rate)
    sample = tuple(abs(item.rate) for item in eligible_funding)
    less = sum(value < absolute_rate for value in sample)
    equal = sum(value == absolute_rate for value in sample)
    percentile = (Decimal(less) + Decimal("0.5") * Decimal(equal)) / Decimal(len(sample))
    if absolute_rate < resolved.minimum_absolute_funding:
        funding_component = Decimal(0)
    else:
        funding_component = _clamp(
            (percentile - resolved.percentile_floor) / (Decimal(1) - resolved.percentile_floor)
        )

    oi_change = (current.open_interest - oi_baseline.open_interest) / oi_baseline.open_interest
    oi_component = _clamp(oi_change / resolved.oi_change_ceiling)
    score = int(
        (Decimal(100) * funding_component * oi_component).quantize(
            Decimal("1"), rounding=ROUND_HALF_UP
        )
    )
    return CrowdingFeature(
        version=resolved.version,
        status=CrowdingStatus.AVAILABLE,
        direction=direction,
        score=score,
        label=_label(score),
        funding_percentile=percentile,
        funding_component=funding_component,
        oi_change_24h=oi_change,
        oi_component=oi_component,
        current_funding=current_rate,
        current_open_interest=current.open_interest,
        baseline_open_interest=oi_baseline.open_interest,
        funding_source_ids=funding_ids,
        current_context_source_id=current.source_id,
        baseline_context_source_id=oi_baseline.source_id,
    )


def calculate_atr_feature(
    candles: tuple[CandleObservation, ...],
    config: VolatilityConfig | None = None,
) -> VolatilityFeature:
    """Derive ATR(14) from completed 15-minute candles grouped into UTC hours."""

    resolved = config or VolatilityConfig()
    hourly = _completed_hourly_bars(candles, resolved.source_interval)

    required = resolved.period + 1
    if len(hourly) < required:
        return VolatilityFeature(
            version=resolved.version,
            status=VolatilityStatus.INSUFFICIENT_HISTORY,
            period=resolved.period,
            interval=resolved.target_interval,
            completed_bars=len(hourly),
            source_ids=tuple(source_id for bar in hourly for source_id in bar[3]),
        )

    window = hourly[-required:]
    true_ranges: list[Decimal] = []
    for previous, current in zip(window, window[1:], strict=False):
        high, low, _close, _source_ids = current
        previous_close = previous[2]
        true_ranges.append(max(high - low, abs(high - previous_close), abs(low - previous_close)))
    atr = sum(true_ranges, start=Decimal(0)) / Decimal(resolved.period)
    if atr <= 0:
        return VolatilityFeature(
            version=resolved.version,
            status=VolatilityStatus.INSUFFICIENT_HISTORY,
            period=resolved.period,
            interval=resolved.target_interval,
            completed_bars=len(hourly),
            source_ids=tuple(source_id for bar in window for source_id in bar[3]),
        )
    return VolatilityFeature(
        version=resolved.version,
        status=VolatilityStatus.AVAILABLE,
        period=resolved.period,
        interval=resolved.target_interval,
        atr=atr,
        completed_bars=len(hourly),
        source_ids=tuple(source_id for bar in window for source_id in bar[3]),
    )


def calculate_candle_trend_feature(
    candles: tuple[CandleObservation, ...],
    config: CandleTrendConfig | None = None,
) -> CandleTrendFeature:
    """Summarize completed candles into deterministic multi-horizon trend signals."""

    resolved = config or CandleTrendConfig()
    hourly = _completed_hourly_bars(candles, resolved.source_interval)
    required = max(
        resolved.fast_period,
        resolved.slow_period + 1,
        resolved.momentum_period + 1,
        2,
    )
    if len(hourly) < required:
        return CandleTrendFeature(
            version=resolved.version,
            status=CandleTrendStatus.INSUFFICIENT_HISTORY,
            interval=resolved.target_interval,
            completed_bars=len(hourly),
            source_ids=tuple(source_id for bar in hourly for source_id in bar[3]),
        )

    window = hourly[-required:]
    closes = [bar[2] for bar in window]
    latest = closes[-1]
    return_1h = _percentage_change(latest, closes[-2])
    return_momentum = _percentage_change(latest, closes[-(resolved.momentum_period + 1)])
    return_slow = _percentage_change(latest, closes[-(resolved.slow_period + 1)])
    fast_sma = sum(closes[-resolved.fast_period :], start=Decimal(0)) / Decimal(
        resolved.fast_period
    )
    slow_sma = sum(closes[-resolved.slow_period :], start=Decimal(0)) / Decimal(
        resolved.slow_period
    )
    price_vs_slow = _percentage_change(latest, slow_sma)
    score = sum(
        (
            _sign(latest - fast_sma),
            _sign(fast_sma - slow_sma),
            _sign(return_momentum),
            _sign(return_slow),
        )
    )
    direction = (
        CandleTrendDirection.UP
        if score >= 2
        else CandleTrendDirection.DOWN
        if score <= -2
        else CandleTrendDirection.FLAT
    )
    return CandleTrendFeature(
        version=resolved.version,
        status=CandleTrendStatus.AVAILABLE,
        interval=resolved.target_interval,
        direction=direction,
        strength=abs(score) * 25,
        completed_bars=len(hourly),
        latest_close=latest,
        return_1h_pct=return_1h,
        return_4h_pct=return_momentum,
        return_24h_pct=return_slow,
        sma_fast=fast_sma,
        sma_slow=slow_sma,
        price_vs_sma_slow_pct=price_vs_slow,
        source_ids=tuple(source_id for bar in window for source_id in bar[3]),
    )


def _completed_hourly_bars(
    candles: tuple[CandleObservation, ...], source_interval: str
) -> list[tuple[Decimal, Decimal, Decimal, tuple[str, ...]]]:
    eligible = sorted(
        (candle for candle in candles if candle.is_final and candle.interval == source_interval),
        key=lambda candle: candle.open_time,
    )
    groups: dict[datetime, list[CandleObservation]] = {}
    for candle in eligible:
        hour = ensure_utc(candle.open_time).replace(minute=0, second=0, microsecond=0)
        groups.setdefault(hour, []).append(candle)
    hourly: list[tuple[Decimal, Decimal, Decimal, tuple[str, ...]]] = []
    for hour in sorted(groups):
        group = sorted(groups[hour], key=lambda candle: candle.open_time)
        if len(group) != 4:
            continue
        hourly.append(
            (
                max(candle.high for candle in group),
                min(candle.low for candle in group),
                group[-1].close,
                tuple(candle.source_id for candle in group),
            )
        )
    return hourly


def _percentage_change(current: Decimal, baseline: Decimal) -> Decimal:
    return ((current / baseline) - Decimal(1)) * Decimal(100)


def _sign(value: Decimal) -> int:
    return 1 if value > 0 else -1 if value < 0 else 0


def calculate_sizing_plan(
    *,
    direction: str,
    entry_price: Decimal,
    equity: Decimal,
    atr: Decimal,
    hourly_funding_rate: Decimal,
    config: SizingConfig | None = None,
) -> SizingPlan:
    """Size loss at the stop, including conservative fees, slippage and funding."""

    if direction not in {"LONG", "SHORT"}:
        raise ValueError("sizing requires LONG or SHORT direction")
    if entry_price <= 0 or equity <= 0 or atr <= 0:
        raise ValueError("entry_price, equity and atr must be positive")
    resolved = config or SizingConfig()
    funding_rate = abs(hourly_funding_rate) * Decimal(resolved.funding_horizon_hours)
    cost_rate = resolved.round_trip_fee_rate + resolved.slippage_rate + funding_rate
    cost_floor = entry_price * cost_rate
    stop_distance = max(atr * resolved.atr_stop_multiple, cost_floor)
    risk_rate = (stop_distance / entry_price) + cost_rate
    risk_budget = equity * resolved.equity_risk_fraction
    uncapped_notional = risk_budget / risk_rate
    notional = min(uncapped_notional, resolved.maximum_notional).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )
    target_distance = stop_distance * resolved.reward_multiple
    if direction == "LONG":
        stop_loss = entry_price - stop_distance
        take_profit = entry_price + target_distance
    else:
        stop_loss = entry_price + stop_distance
        take_profit = entry_price - target_distance
    if stop_loss <= 0 or take_profit <= 0:
        raise ValueError("calculated stop or target is not a valid price")
    return SizingPlan(
        version=resolved.version,
        equity=equity,
        risk_budget=risk_budget,
        atr=atr,
        stop_distance=stop_distance,
        cost_rate=cost_rate,
        risk_rate=risk_rate,
        notional=notional,
        leverage=resolved.leverage,
        stop_loss=stop_loss,
        take_profit=take_profit,
    )


def _valid_baseline_time(
    as_of: AwareDatetime,
    baseline: PerpContextObservation,
    tolerance: timedelta,
) -> bool:
    target = ensure_utc(as_of) - timedelta(hours=24)
    observed = ensure_utc(baseline.observed_at)
    return abs(observed - target) <= tolerance and ensure_utc(baseline.available_at) <= ensure_utc(
        as_of
    )


def _unavailable(
    config: CrowdingConfig,
    status: CrowdingStatus,
    direction: CrowdingDirection,
    current: PerpContextObservation,
    funding_ids: tuple[str, ...],
    baseline: PerpContextObservation | None,
) -> CrowdingFeature:
    return CrowdingFeature(
        version=config.version,
        status=status,
        direction=direction,
        current_funding=current.funding_rate,
        current_open_interest=current.open_interest,
        baseline_open_interest=baseline.open_interest if baseline else None,
        funding_source_ids=funding_ids,
        current_context_source_id=current.source_id,
        baseline_context_source_id=baseline.source_id if baseline else None,
    )


def _direction(rate: Decimal) -> CrowdingDirection:
    if rate > 0:
        return CrowdingDirection.CROWDED_LONGS
    if rate < 0:
        return CrowdingDirection.CROWDED_SHORTS
    return CrowdingDirection.NEUTRAL


def _clamp(value: Decimal) -> Decimal:
    return max(Decimal(0), min(Decimal(1), value))


def _label(score: int) -> CrowdingLabel:
    if score >= 80:
        return CrowdingLabel.EXTREME
    if score >= 60:
        return CrowdingLabel.HIGH
    if score >= 30:
        return CrowdingLabel.ELEVATED
    return CrowdingLabel.NORMAL
