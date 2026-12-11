from decimal import Decimal
from enum import StrEnum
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
    intent_id: UUID
    revision: int = Field(ge=1)
    created_at: AwareDatetime
    symbol: str = Field(pattern=r"^[A-Z0-9]{2,12}$")
    side: Side
    notional: Decimal = Field(gt=0)
    order_type: OrderType
    limit_price: Decimal = Field(gt=0)
    leverage: int = Field(ge=1)
    stop_loss: Decimal = Field(gt=0)
    take_profit: Decimal = Field(gt=0)
    reduce_only: bool
    time_in_force: TimeInForce
    thesis: str = Field(min_length=1, max_length=2_000)
    invalidation_condition: str = Field(min_length=1, max_length=1_000)

    @model_validator(mode="after")
    def validate_price_geometry(self) -> "OrderIntent":
        if self.side is Side.BUY and not (self.stop_loss < self.limit_price < self.take_profit):
            raise ValueError("BUY requires stop_loss < limit_price < take_profit")
        if self.side is Side.SELL and not (self.take_profit < self.limit_price < self.stop_loss):
            raise ValueError("SELL requires take_profit < limit_price < stop_loss")
        if self.time_in_force is TimeInForce.ALO and self.reduce_only:
            raise ValueError("reduce-only protection cannot use post-only ALO")
        return self
