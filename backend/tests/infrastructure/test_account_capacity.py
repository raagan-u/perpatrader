from decimal import Decimal
from typing import Any

import pytest

from perpatrader.infrastructure.account_capacity import (
    HyperliquidSizingAccountCapacitySource,
)


class FakeAccountStateSource:
    def __init__(self, state: dict[str, Any]) -> None:
        self.state = state

    def account_state(self) -> dict[str, Any]:
        return self.state


@pytest.mark.asyncio
async def test_hyperliquid_capacity_uses_live_equity_and_withdrawable_margin() -> None:
    source = HyperliquidSizingAccountCapacitySource(
        FakeAccountStateSource(
            {
                "marginSummary": {"accountValue": "1234.56"},
                "withdrawable": "321.09",
            }
        )
    )

    capacity = await source.load("trader")

    assert capacity.equity == Decimal("1234.56")
    assert capacity.available_margin == Decimal("321.09")


@pytest.mark.asyncio
async def test_hyperliquid_capacity_fails_closed_without_funded_margin() -> None:
    source = HyperliquidSizingAccountCapacitySource(
        FakeAccountStateSource(
            {
                "marginSummary": {"accountValue": "100"},
                "withdrawable": "0",
            }
        )
    )

    with pytest.raises(ValueError, match="positive equity and margin"):
        await source.load("trader")
