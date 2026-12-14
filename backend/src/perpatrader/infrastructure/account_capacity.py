import asyncio
from decimal import Decimal
from typing import Any, Protocol

from sqlalchemy.ext.asyncio import AsyncSession

from perpatrader.application.account_capacity import SizingAccountCapacity
from perpatrader.infrastructure.db.execution_repository import STARTING_EQUITY
from perpatrader.infrastructure.db.models import PaperAccountRecord


class AccountStateSource(Protocol):
    def account_state(self) -> dict[str, Any]: ...


class PaperSizingAccountCapacitySource:
    """Return local paper values consumed by deterministic sizing."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def load(self, actor_id: str) -> SizingAccountCapacity:
        account = await self.session.get(PaperAccountRecord, actor_id)
        if account is None:
            return SizingAccountCapacity(
                equity=STARTING_EQUITY,
                available_margin=STARTING_EQUITY,
            )
        return SizingAccountCapacity(
            equity=account.equity,
            available_margin=account.available_margin,
        )


class HyperliquidSizingAccountCapacitySource:
    """Return live TESTNET or read-only MAINNET capacity without exposing raw account state."""

    def __init__(self, gateway: AccountStateSource) -> None:
        self.gateway = gateway

    async def load(self, actor_id: str) -> SizingAccountCapacity:
        del actor_id  # This process is configured for one master account via its agent wallet.
        state = await asyncio.to_thread(self.gateway.account_state)
        summary = state.get("marginSummary")
        if not isinstance(summary, dict):
            raise ValueError("Hyperliquid account state has no margin summary")
        equity = Decimal(str(summary.get("accountValue", "0")))
        available_margin = Decimal(str(state.get("withdrawable", "0")))
        if equity <= 0 or available_margin <= 0:
            raise ValueError("Hyperliquid account must have positive equity and margin")
        return SizingAccountCapacity(
            equity=equity,
            available_margin=available_margin,
        )
