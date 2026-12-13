from decimal import Decimal
from typing import Protocol

from pydantic import Field

from perpatrader.domain.common import DomainModel


class SizingAccountCapacity(DomainModel):
    """The bounded account values that deterministic sizing is allowed to consume."""

    equity: Decimal = Field(gt=0)
    available_margin: Decimal = Field(gt=0)


class SizingAccountCapacitySource(Protocol):
    async def load(self, actor_id: str) -> SizingAccountCapacity: ...
