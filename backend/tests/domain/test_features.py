from datetime import UTC, datetime, timedelta
from decimal import Decimal

from perpatrader.domain.features import (
    CrowdingDirection,
    CrowdingLabel,
    CrowdingStatus,
    calculate_crowding_score,
)
from perpatrader.domain.market import FundingObservation, PerpContextObservation

AS_OF = datetime(2026, 12, 11, 12, 0, tzinfo=UTC)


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
