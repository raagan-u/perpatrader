from datetime import UTC, datetime, timedelta
from decimal import Decimal

from perpatrader.domain.orders import Side
from perpatrader.domain.risk import GateCode, Network, RiskContext, RiskGate, RiskLimits
from tests.domain.test_orders import intent

AS_OF = datetime(2026, 12, 11, 4, 0, tzinfo=UTC)
LIMITS = RiskLimits(
    network=Network.PAPER,
    allowed_symbols=frozenset({"BTC", "ETH", "SOL"}),
    max_order_notional=Decimal("5000"),
    max_leverage=3,
    max_daily_loss=Decimal("500"),
    max_price_deviation_bps=Decimal("25"),
    market_max_age_seconds=5,
    account_max_age_seconds=10,
)


def context(**overrides: object) -> RiskContext:
    values: dict[str, object] = {
        "as_of": AS_OF,
        "network": Network.PAPER,
        "mark_price": Decimal("100000"),
        "market_available_at": AS_OF - timedelta(seconds=1),
        "account_available_at": AS_OF - timedelta(seconds=2),
        "daily_pnl": Decimal("25"),
        "approval_valid": True,
    }
    values.update(overrides)
    return RiskContext.model_validate(values)


def failed_codes(**context_overrides: object) -> set[GateCode]:
    decision = RiskGate().evaluate(
        intent=intent(), context=context(**context_overrides), limits=LIMITS
    )
    return {check.code for check in decision.checks if not check.passed}


def test_gate_passes_complete_fresh_approved_intent() -> None:
    decision = RiskGate().evaluate(intent=intent(), context=context(), limits=LIMITS)

    assert decision.passed is True
    assert len(decision.checks) == len(GateCode)


def test_gate_reports_every_failure_instead_of_short_circuiting() -> None:
    failures = failed_codes(
        market_available_at=AS_OF - timedelta(seconds=30),
        daily_pnl=Decimal("-501"),
        approval_valid=False,
    )

    assert failures == {
        GateCode.DAILY_LOSS,
        GateCode.MARKET_FRESHNESS,
        GateCode.APPROVAL,
    }


def test_kill_switch_blocks_opening_but_allows_reduce_only() -> None:
    opening = RiskGate().evaluate(
        intent=intent(), context=context(kill_switch_active=True), limits=LIMITS
    )
    closing = RiskGate().evaluate(
        intent=intent(
            side=Side.SELL,
            reduce_only=True,
            stop_loss=Decimal("102000"),
            take_profit=Decimal("96000"),
        ),
        context=context(kill_switch_active=True),
        limits=LIMITS,
    )

    assert opening.passed is False
    assert GateCode.OPERATING_STATE in {check.code for check in opening.checks if not check.passed}
    assert closing.passed is True
