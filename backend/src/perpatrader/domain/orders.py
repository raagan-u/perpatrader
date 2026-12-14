from decimal import ROUND_DOWN, ROUND_UP, Decimal
from enum import StrEnum
from hashlib import sha256
from uuid import UUID

from pydantic import AwareDatetime, Field, model_validator

from perpatrader.domain.common import DomainModel


class Side(StrEnum):
    BUY = "BUY"
    SELL = "SELL"


class OrderType(StrEnum):
    LIMIT = "LIMIT"


class TimeInForce(StrEnum):
    IOC = "IOC"
    GTC = "GTC"
    ALO = "ALO"


class OrderIntent(DomainModel):
    """Immutable proposal shared by pipeline, approval, gate, persistence, and venues."""

    intent_id: UUID
    revision: int = Field(ge=1)
    created_at: AwareDatetime
    symbol: str = Field(pattern=r"^[A-Z0-9]{2,12}$")
    side: Side
    notional: Decimal = Field(gt=0)
    order_type: OrderType
    limit_price: Decimal = Field(gt=0)
    leverage: int = Field(ge=1)
    stop_loss: Decimal | None = Field(default=None, gt=0)
    take_profit: Decimal = Field(gt=0)
    reduce_only: bool
    time_in_force: TimeInForce
    thesis: str = Field(min_length=1, max_length=2_000)
    invalidation_condition: str = Field(min_length=1, max_length=1_000)

    @model_validator(mode="after")
    def validate_price_geometry(self) -> "OrderIntent":
        if self.stop_loss is not None:
            if self.side is Side.BUY and not (self.stop_loss < self.limit_price < self.take_profit):
                raise ValueError("BUY requires stop_loss < limit_price < take_profit")
            if self.side is Side.SELL and not (
                self.take_profit < self.limit_price < self.stop_loss
            ):
                raise ValueError("SELL requires take_profit < limit_price < stop_loss")
        if self.time_in_force is TimeInForce.ALO and self.reduce_only:
            raise ValueError("reduce-only protection cannot use post-only ALO")
        return self


EXIT_CROSS_BPS = Decimal(30)  # inside the gate's 50 bps price band


def marketable_exit_price(
    side: Side, mark: Decimal, cross_bps: Decimal = EXIT_CROSS_BPS
) -> Decimal:
    """Limit that crosses the spread so a reduce-only IOC can actually match the book.

    An IOC priced exactly at the mark rests nowhere and is rejected by the venue with
    "could not immediately match"; a BUY must be priced above the mark and a SELL below it.
    """
    factor = Decimal(1) + cross_bps / Decimal(10_000) * (1 if side is Side.BUY else -1)
    return mark * factor


class OrderState(StrEnum):
    INTENT = "INTENT"
    CHECKED = "CHECKED"
    SUBMITTING = "SUBMITTING"
    SUBMITTED = "SUBMITTED"
    SUBMIT_UNKNOWN = "SUBMIT_UNKNOWN"
    ACKNOWLEDGED = "ACKNOWLEDGED"
    CANCEL_REQUESTED = "CANCEL_REQUESTED"
    PARTIALLY_FILLED = "PARTIALLY_FILLED"
    FILLED = "FILLED"
    CANCELLED = "CANCELLED"
    REJECTED = "REJECTED"
    EXPIRED = "EXPIRED"


_ALLOWED_TRANSITIONS: dict[OrderState, frozenset[OrderState]] = {
    OrderState.INTENT: frozenset({OrderState.CHECKED, OrderState.REJECTED}),
    OrderState.CHECKED: frozenset(
        {OrderState.SUBMITTING, OrderState.SUBMITTED, OrderState.REJECTED}
    ),
    OrderState.SUBMITTING: frozenset(
        {OrderState.SUBMITTED, OrderState.SUBMIT_UNKNOWN, OrderState.REJECTED}
    ),
    OrderState.SUBMITTED: frozenset(
        {
            OrderState.ACKNOWLEDGED,
            OrderState.FILLED,
            OrderState.SUBMIT_UNKNOWN,
            OrderState.REJECTED,
            OrderState.EXPIRED,
        }
    ),
    OrderState.SUBMIT_UNKNOWN: frozenset(
        {OrderState.ACKNOWLEDGED, OrderState.FILLED, OrderState.REJECTED, OrderState.EXPIRED}
    ),
    OrderState.ACKNOWLEDGED: frozenset(
        {
            OrderState.CANCEL_REQUESTED,
            OrderState.PARTIALLY_FILLED,
            OrderState.FILLED,
            OrderState.CANCELLED,
            OrderState.REJECTED,
            OrderState.EXPIRED,
        }
    ),
    OrderState.PARTIALLY_FILLED: frozenset(
        {
            OrderState.PARTIALLY_FILLED,
            OrderState.CANCEL_REQUESTED,
            OrderState.FILLED,
            OrderState.CANCELLED,
            OrderState.EXPIRED,
        }
    ),
    OrderState.CANCEL_REQUESTED: frozenset(
        {OrderState.CANCELLED, OrderState.FILLED, OrderState.PARTIALLY_FILLED}
    ),
    OrderState.FILLED: frozenset(),
    OrderState.CANCELLED: frozenset(),
    OrderState.REJECTED: frozenset(),
    OrderState.EXPIRED: frozenset(),
}


def transition_order(current: OrderState, target: OrderState) -> OrderState:
    """Validate repository lifecycle changes and return the accepted target state."""
    if target not in _ALLOWED_TRANSITIONS[current]:
        raise ValueError(f"invalid order transition: {current.value} -> {target.value}")
    return target


class VenueRules(DomainModel):
    tick_size: Decimal = Field(gt=0)
    lot_size: Decimal = Field(gt=0)
    minimum_notional: Decimal = Field(gt=0)


class NormalizedOrder(DomainModel):
    price: Decimal = Field(gt=0)
    quantity: Decimal = Field(gt=0)
    notional: Decimal = Field(gt=0)


def normalize_order(*, intent: OrderIntent, rules: VenueRules) -> NormalizedOrder:
    """Round without increasing exposure and return venue-safe order values."""
    price_rounding = ROUND_DOWN if intent.side is Side.BUY else ROUND_UP
    price = (intent.limit_price / rules.tick_size).to_integral_value(
        rounding=price_rounding
    ) * rules.tick_size
    raw_quantity = intent.notional / price
    quantity = (raw_quantity / rules.lot_size).to_integral_value(
        rounding=ROUND_DOWN
    ) * rules.lot_size
    notional = price * quantity
    if quantity <= 0 or notional < rules.minimum_notional:
        raise ValueError("rounded order is below the venue minimum notional")
    return NormalizedOrder(price=price, quantity=quantity, notional=notional)


def client_order_id(*, intent: OrderIntent, network: str) -> str:
    """Stable retry key scoped to an immutable intent revision and execution network."""

    material = f"{network.upper()}:{intent.intent_id}:{intent.revision}".encode()
    return f"0x{sha256(material).hexdigest()[:32]}"


def child_client_order_id(parent_client_order_id: str, purpose: str) -> str:
    """Stable 16-byte venue cloid derived from an entry cloid and child purpose."""

    material = f"{parent_client_order_id}:{purpose.upper()}".encode()
    return f"0x{sha256(material).hexdigest()[:32]}"
