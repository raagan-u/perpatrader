from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID

import pytest
from pydantic import ValidationError

from perpatrader.domain.orders import (
    OrderIntent,
    OrderState,
    OrderType,
    Side,
    TimeInForce,
    VenueRules,
    client_order_id,
    normalize_order,
    transition_order,
)


def intent(**overrides: object) -> OrderIntent:
    values: dict[str, object] = {
        "intent_id": UUID("018f47a8-12f0-7c50-a591-2f7cda72c001"),
        "revision": 1,
        "created_at": datetime(2026, 12, 11, tzinfo=UTC),
        "symbol": "BTC",
        "side": Side.BUY,
        "notional": Decimal("1000"),
        "order_type": OrderType.LIMIT,
        "limit_price": Decimal("100000"),
        "leverage": 2,
        "stop_loss": Decimal("98000"),
        "take_profit": Decimal("104000"),
        "reduce_only": False,
        "time_in_force": TimeInForce.IOC,
        "thesis": "Trend and derivatives evidence agree.",
        "invalidation_condition": "One-hour close below the structural low.",
    }
    values.update(overrides)
    return OrderIntent.model_validate(values)


def test_order_intent_is_immutable_and_uses_decimals() -> None:
    order_intent = intent()

    assert order_intent.notional == Decimal("1000")
    with pytest.raises(ValidationError):
        order_intent.notional = Decimal("2000")  # type: ignore[misc]


def test_buy_intent_rejects_stop_on_wrong_side() -> None:
    with pytest.raises(ValidationError, match="BUY requires"):
        intent(stop_loss=Decimal("101000"))


def test_float_prices_are_rejected() -> None:
    with pytest.raises(ValidationError, match="floating-point"):
        intent(limit_price=100000.0)


def test_order_state_machine_accepts_full_and_partial_fill_paths() -> None:
    state = OrderState.INTENT
    for target in (
        OrderState.CHECKED,
        OrderState.SUBMITTED,
        OrderState.ACKNOWLEDGED,
        OrderState.PARTIALLY_FILLED,
        OrderState.FILLED,
    ):
        state = transition_order(state, target)
    assert state is OrderState.FILLED


@pytest.mark.parametrize(
    ("current", "target"),
    (
        (OrderState.INTENT, OrderState.FILLED),
        (OrderState.CHECKED, OrderState.ACKNOWLEDGED),
        (OrderState.FILLED, OrderState.CANCELLED),
    ),
)
def test_order_state_machine_rejects_invalid_transitions(
    current: OrderState, target: OrderState
) -> None:
    with pytest.raises(ValueError, match="invalid order transition"):
        transition_order(current, target)


def test_venue_rounding_uses_tick_and_lot_sizes_without_increasing_notional() -> None:
    normalized = normalize_order(
        intent=intent(limit_price=Decimal("100000.07"), notional=Decimal("1000")),
        rules=VenueRules(
            tick_size=Decimal("0.1"),
            lot_size=Decimal("0.00001"),
            minimum_notional=Decimal("10"),
        ),
    )

    assert normalized.price == Decimal("100000.0")
    assert normalized.quantity == Decimal("0.01")
    assert normalized.notional <= Decimal("1000")


def test_venue_rounding_rejects_below_minimum_notional() -> None:
    with pytest.raises(ValueError, match="minimum notional"):
        normalize_order(
            intent=intent(notional=Decimal("5")),
            rules=VenueRules(
                tick_size=Decimal("0.1"),
                lot_size=Decimal("0.00001"),
                minimum_notional=Decimal("10"),
            ),
        )


def test_client_order_id_is_stable_for_retries_and_scoped_by_network() -> None:
    order_intent = intent()

    first = client_order_id(intent=order_intent, network="TESTNET")
    retry = client_order_id(intent=order_intent, network="TESTNET")
    mainnet = client_order_id(intent=order_intent, network="MAINNET")

    assert first == retry
    assert first != mainnet
    assert len(first) <= 64


def test_exit_limits_cross_the_spread_inside_the_gate_price_band() -> None:
    from decimal import Decimal

    from perpatrader.domain.orders import Side, marketable_exit_price

    mark = Decimal("50000")
    assert marketable_exit_price(Side.BUY, mark) == Decimal("50150")  # above the ask
    assert marketable_exit_price(Side.SELL, mark) == Decimal("49850")  # below the bid
    for side in (Side.BUY, Side.SELL):
        deviation_bps = abs(marketable_exit_price(side, mark) - mark) / mark * 10_000
        assert deviation_bps <= 50
