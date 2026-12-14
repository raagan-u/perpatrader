from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import ROUND_DOWN, ROUND_UP, Decimal
from math import floor, log10
from typing import Any, Protocol, cast

import eth_account
from eth_account.signers.local import LocalAccount
from hyperliquid.exchange import Exchange  # type: ignore[import-untyped]
from hyperliquid.info import Info  # type: ignore[import-untyped]
from hyperliquid.utils import constants  # type: ignore[import-untyped]
from hyperliquid.utils.types import Cloid  # type: ignore[import-untyped]

from perpatrader.domain.orders import Side, TimeInForce

TESTNET_API_URL = constants.TESTNET_API_URL
MINIMUM_ORDER_NOTIONAL = Decimal("10")


class HyperliquidOrderRejected(ValueError):
    pass


@dataclass(frozen=True)
class HyperliquidSymbolMetadata:
    symbol: str
    size_decimals: int
    max_leverage: int
    minimum_notional: Decimal = MINIMUM_ORDER_NOTIONAL

    @property
    def lot_size(self) -> Decimal:
        return Decimal(1).scaleb(-self.size_decimals)

    def tick_size(self, price: Decimal) -> Decimal:
        if price <= 0:
            raise ValueError("price must be positive")
        significant_tick_exponent = floor(log10(float(price))) - 4
        decimal_limit_exponent = self.size_decimals - 6
        return Decimal(1).scaleb(max(significant_tick_exponent, decimal_limit_exponent))

    def normalize(
        self, *, side: Side, price: Decimal, quantity: Decimal
    ) -> tuple[Decimal, Decimal]:
        price_rounding = ROUND_DOWN if side is Side.BUY else ROUND_UP
        tick = self.tick_size(price)
        normalized_price = (price / tick).to_integral_value(rounding=price_rounding) * tick
        normalized_quantity = (quantity / self.lot_size).to_integral_value(
            rounding=ROUND_DOWN
        ) * self.lot_size
        if normalized_quantity <= 0:
            raise ValueError("quantity rounds to zero at venue lot size")
        if normalized_price * normalized_quantity < self.minimum_notional:
            raise ValueError("order is below Hyperliquid's minimum notional")
        return normalized_price, normalized_quantity


@dataclass(frozen=True)
class HyperliquidOrderAck:
    venue_order_id: str | None
    status: str
    filled_quantity: Decimal
    average_fill_price: Decimal | None
    raw: dict[str, Any]


class HyperliquidInfoClient(Protocol):
    def meta(self) -> dict[str, Any]: ...
    def user_state(self, address: str) -> dict[str, Any]: ...
    def frontend_open_orders(self, address: str) -> list[dict[str, Any]]: ...
    def user_fills(self, address: str) -> list[dict[str, Any]]: ...
    def query_order_by_cloid(self, user: str, cloid: Cloid) -> dict[str, Any]: ...


class HyperliquidExchangeClient(Protocol):
    def update_leverage(self, leverage: int, name: str, is_cross: bool = True) -> Any: ...
    def order(
        self,
        name: str,
        is_buy: bool,
        sz: float,
        limit_px: float,
        order_type: dict[str, Any],
        reduce_only: bool = False,
        cloid: Cloid | None = None,
    ) -> dict[str, Any]: ...
    def cancel_by_cloid(self, name: str, cloid: Cloid) -> dict[str, Any]: ...


class HyperliquidTestnetGateway:
    """Official-SDK boundary permanently pinned to Hyperliquid testnet."""

    def __init__(
        self,
        *,
        private_key: str,
        account_address: str,
        timeout_seconds: float,
        info: HyperliquidInfoClient | None = None,
        exchange: HyperliquidExchangeClient | None = None,
    ) -> None:
        wallet: LocalAccount = eth_account.Account.from_key(private_key)
        if wallet.address.lower() == account_address.lower():
            raise ValueError("use a trade-only API wallet; the account address must differ")
        self.account_address = account_address
        self.wallet_address = wallet.address
        self.info = info or cast(
            HyperliquidInfoClient,
            Info(TESTNET_API_URL, skip_ws=True, timeout=timeout_seconds),
        )
        self.exchange = exchange or cast(
            HyperliquidExchangeClient,
            Exchange(
                wallet,
                TESTNET_API_URL,
                account_address=account_address,
                timeout=timeout_seconds,
            ),
        )
        self._metadata: dict[str, HyperliquidSymbolMetadata] | None = None

    def metadata(self, symbol: str) -> HyperliquidSymbolMetadata:
        """Return cached venue constraints used before each TESTNET submission."""
        if self._metadata is None:
            self._metadata = {
                str(item["name"]): HyperliquidSymbolMetadata(
                    symbol=str(item["name"]),
                    size_decimals=int(item["szDecimals"]),
                    max_leverage=int(item["maxLeverage"]),
                )
                for item in self.info.meta()["universe"]
                if not bool(item.get("isDelisted", False))
            }
        try:
            return self._metadata[symbol]
        except KeyError as exc:
            raise ValueError(f"unsupported Hyperliquid testnet symbol: {symbol}") from exc

    def account_state(self) -> dict[str, Any]:
        return self.info.user_state(self.account_address)

    def open_orders(self) -> list[dict[str, Any]]:
        return self.info.frontend_open_orders(self.account_address)

    def fills(self) -> list[dict[str, Any]]:
        return self.info.user_fills(self.account_address)

    def query_by_client_id(self, client_id: str) -> dict[str, Any]:
        return self.info.query_order_by_cloid(self.account_address, Cloid.from_str(client_id))

    def place_limit(
        self,
        *,
        symbol: str,
        side: Side,
        quantity: Decimal,
        price: Decimal,
        time_in_force: TimeInForce,
        reduce_only: bool,
        client_id: str,
        leverage: int | None = None,
    ) -> HyperliquidOrderAck:
        """Submit one client-identified TESTNET limit and return its parsed outcome."""
        metadata = self.metadata(symbol)
        normalized_price, normalized_quantity = metadata.normalize(
            side=side, price=price, quantity=quantity
        )
        if leverage is not None:
            if leverage > metadata.max_leverage:
                raise ValueError("leverage exceeds Hyperliquid symbol maximum")
            self.exchange.update_leverage(leverage, symbol, is_cross=False)
        response = self.exchange.order(
            symbol,
            side is Side.BUY,
            float(normalized_quantity),
            float(normalized_price),
            {"limit": {"tif": time_in_force.value.title()}},
            reduce_only=reduce_only,
            cloid=Cloid.from_str(client_id),
        )
        return _parse_order_response(response)

    def place_trigger(
        self,
        *,
        symbol: str,
        side: Side,
        quantity: Decimal,
        trigger_price: Decimal,
        kind: str,
        client_id: str,
    ) -> HyperliquidOrderAck:
        """Place a venue-hosted reduce-only stop-loss or take-profit trigger."""
        if kind not in {"sl", "tp"}:
            raise ValueError("trigger kind must be sl or tp")
        metadata = self.metadata(symbol)
        normalized_price, normalized_quantity = metadata.normalize(
            side=side, price=trigger_price, quantity=quantity
        )
        response = self.exchange.order(
            symbol,
            side is Side.BUY,
            float(normalized_quantity),
            float(normalized_price),
            {
                "trigger": {
                    "triggerPx": float(normalized_price),
                    "isMarket": True,
                    "tpsl": kind,
                }
            },
            reduce_only=True,
            cloid=Cloid.from_str(client_id),
        )
        return _parse_order_response(response)

    def cancel(self, *, symbol: str, client_id: str) -> dict[str, Any]:
        return self.exchange.cancel_by_cloid(symbol, Cloid.from_str(client_id))


def daily_realized_pnl(fills: list[dict[str, Any]], now: datetime) -> Decimal:
    """Net realized P&L since 00:00 UTC: closed P&L minus fees across the venue's fills.

    Unrealized P&L is deliberately excluded; the gate's daily-loss limit acts on losses that have
    actually been taken today.
    """
    midnight_ms = int(
        now.astimezone(UTC).replace(hour=0, minute=0, second=0, microsecond=0).timestamp() * 1_000
    )
    total = Decimal("0")
    for fill in fills:
        if int(fill.get("time", 0)) >= midnight_ms:
            total += Decimal(str(fill.get("closedPnl", "0"))) - Decimal(str(fill.get("fee", "0")))
    return total


def _parse_order_response(response: dict[str, Any]) -> HyperliquidOrderAck:
    if response.get("status") != "ok":
        raise HyperliquidOrderRejected(
            f"Hyperliquid rejected request: {response.get('response', response)}"
        )
    statuses = response.get("response", {}).get("data", {}).get("statuses", [])
    if len(statuses) != 1:
        raise RuntimeError("Hyperliquid returned an unexpected order acknowledgement")
    status = statuses[0]
    if "error" in status:
        raise HyperliquidOrderRejected(str(status["error"]))
    if "resting" in status:
        return HyperliquidOrderAck(
            venue_order_id=str(status["resting"]["oid"]),
            status="ACKNOWLEDGED",
            filled_quantity=Decimal("0"),
            average_fill_price=None,
            raw=response,
        )
    if "filled" in status:
        filled = status["filled"]
        return HyperliquidOrderAck(
            venue_order_id=str(filled["oid"]),
            status="FILLED",
            filled_quantity=Decimal(str(filled["totalSz"])),
            average_fill_price=Decimal(str(filled["avgPx"])),
            raw=response,
        )
    raise RuntimeError("Hyperliquid returned an unknown order status")
