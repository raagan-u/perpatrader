from decimal import Decimal
from typing import Any

import pytest

from perpatrader.domain.orders import Side, TimeInForce
from perpatrader.infrastructure.hyperliquid_execution import (
    HyperliquidSymbolMetadata,
    HyperliquidTestnetGateway,
)


class FakeInfo:
    def meta(self) -> dict[str, Any]:
        return {"universe": [{"name": "BTC", "szDecimals": 5, "maxLeverage": 40}]}

    def user_state(self, address: str) -> dict[str, Any]:
        return {"address": address}

    def frontend_open_orders(self, address: str) -> list[dict[str, Any]]:
        return []

    def user_fills(self, address: str) -> list[dict[str, Any]]:
        return []

    def query_order_by_cloid(self, user: str, cloid: object) -> dict[str, Any]:
        return {"status": "open"}


class FakeExchange:
    def __init__(self) -> None:
        self.orders: list[tuple[object, ...]] = []
        self.leverage: tuple[int, str, bool] | None = None

    def update_leverage(self, leverage: int, name: str, is_cross: bool = True) -> Any:
        self.leverage = (leverage, name, is_cross)
        return {"status": "ok"}

    def order(self, *args: object, **kwargs: object) -> dict[str, Any]:
        self.orders.append((*args, kwargs))
        return {
            "status": "ok",
            "response": {"data": {"statuses": [{"resting": {"oid": 123}}]}},
        }

    def cancel_by_cloid(self, name: str, cloid: object) -> dict[str, Any]:
        return {"status": "ok"}


def test_symbol_rules_enforce_tick_lot_and_minimum() -> None:
    metadata = HyperliquidSymbolMetadata(symbol="BTC", size_decimals=5, max_leverage=40)
    price, quantity = metadata.normalize(
        side=Side.BUY, price=Decimal("50123.87"), quantity=Decimal("0.001239")
    )
    assert price == Decimal("50123")
    assert quantity == Decimal("0.00123")
    with pytest.raises(ValueError, match="minimum notional"):
        metadata.normalize(side=Side.BUY, price=Decimal("50000"), quantity=Decimal("0.00001"))


def test_gateway_places_order_with_cloid_and_isolated_leverage() -> None:
    exchange = FakeExchange()
    gateway = HyperliquidTestnetGateway(
        private_key="0x" + "11" * 32,
        account_address="0x2222222222222222222222222222222222222222",
        timeout_seconds=1,
        info=FakeInfo(),  # type: ignore[arg-type]
        exchange=exchange,  # type: ignore[arg-type]
    )
    ack = gateway.place_limit(
        symbol="BTC",
        side=Side.BUY,
        quantity=Decimal("0.00123"),
        price=Decimal("50123.87"),
        time_in_force=TimeInForce.GTC,
        reduce_only=False,
        client_id="0x" + "ab" * 16,
        leverage=2,
    )
    assert ack.venue_order_id == "123"
    assert ack.status == "ACKNOWLEDGED"
    assert exchange.leverage == (2, "BTC", False)
    assert len(exchange.orders) == 1


def test_daily_realized_pnl_counts_only_todays_fills_net_of_fees() -> None:
    from datetime import UTC, datetime
    from decimal import Decimal

    from perpatrader.infrastructure.hyperliquid_execution import daily_realized_pnl

    now = datetime(2026, 12, 14, 9, 30, tzinfo=UTC)
    midnight = int(datetime(2026, 12, 14, tzinfo=UTC).timestamp() * 1_000)
    fills = [
        {"time": midnight - 1, "closedPnl": "-500", "fee": "1"},  # yesterday: ignored
        {"time": midnight, "closedPnl": "-30", "fee": "0.5"},
        {"time": midnight + 3_600_000, "closedPnl": "10", "fee": "0.25"},
        {"time": midnight + 7_200_000, "closedPnl": "0", "fee": "0.1"},  # opening fill: fee only
    ]
    assert daily_realized_pnl(fills, now) == Decimal("-30") - Decimal("0.5") + Decimal(
        "10"
    ) - Decimal("0.25") - Decimal("0.1")
    assert daily_realized_pnl([], now) == Decimal("0")
