from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID

import pytest
from pydantic import ValidationError

from perpatrader.domain.orders import OrderIntent, OrderType, Side, TimeInForce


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
