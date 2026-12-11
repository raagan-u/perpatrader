from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError

from perpatrader.domain.decisions import (
    AnalysisOutcome,
    DataRequirement,
    DecisionReadinessPolicy,
    JudgeDecision,
    NoDecisionReason,
)

AS_OF = datetime(2026, 12, 11, 4, 0, tzinfo=UTC)


def test_optional_forming_candle_degrades_without_blocking() -> None:
    report = DecisionReadinessPolicy().evaluate(
        as_of=AS_OF,
        requirements=(
            DataRequirement(
                name="mark",
                critical=True,
                available_at=AS_OF - timedelta(seconds=1),
                max_age=timedelta(seconds=5),
                source_id="mark-1",
            ),
            DataRequirement(
                name="forming_candle",
                critical=False,
                available_at=None,
                max_age=timedelta(seconds=5),
            ),
        ),
    )

    assert report.ready is True
    assert report.no_decision_reason is None
    assert report.degradations == ("forming_candle",)


@pytest.mark.parametrize(
    ("available_at", "expected"),
    [
        (None, NoDecisionReason.CRITICAL_DATA_MISSING),
        (AS_OF - timedelta(minutes=1), NoDecisionReason.CRITICAL_DATA_STALE),
        (AS_OF + timedelta(seconds=1), NoDecisionReason.CRITICAL_DATA_FROM_FUTURE),
    ],
)
def test_critical_evidence_failure_forces_no_decision(
    available_at: datetime | None, expected: NoDecisionReason
) -> None:
    report = DecisionReadinessPolicy().evaluate(
        as_of=AS_OF,
        requirements=(
            DataRequirement(
                name="mark",
                critical=True,
                available_at=available_at,
                max_age=timedelta(seconds=5),
            ),
        ),
    )

    assert report.ready is False
    assert report.no_decision_reason is expected


def test_no_trade_and_no_decision_require_different_reasons() -> None:
    no_trade = JudgeDecision(
        verdict=AnalysisOutcome.NO_TRADE,
        confidence=72,
        summary="Evidence is complete but the edge does not cover costs.",
        evidence_ids=("snapshot-1",),
        no_trade_reason="Insufficient cost-adjusted reward.",
    )
    assert no_trade.no_decision_reason is None

    with pytest.raises(ValidationError, match="NO_DECISION requires"):
        JudgeDecision(
            verdict=AnalysisOutcome.NO_DECISION,
            confidence=0,
            summary="Cannot decide.",
            evidence_ids=(),
            no_trade_reason="No edge.",
        )
