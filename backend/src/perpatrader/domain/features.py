from datetime import timedelta
from decimal import ROUND_HALF_UP, Decimal
from enum import StrEnum

from pydantic import AwareDatetime, Field

from perpatrader.domain.common import DomainModel, ensure_utc
from perpatrader.domain.market import FundingObservation, PerpContextObservation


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


def calculate_crowding_score(
    *,
    as_of: AwareDatetime,
    current: PerpContextObservation,
    funding_history: tuple[FundingObservation, ...],
    oi_baseline: PerpContextObservation | None,
    config: CrowdingConfig | None = None,
) -> CrowdingFeature:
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
