import asyncio
from datetime import UTC, datetime
from decimal import Decimal
from typing import NoReturn
from uuid import UUID

from perpatrader.application.execution import (
    ApprovalCommand,
    ApprovalResult,
    DeskAccount,
    DeskSnapshot,
    ExecutionCandidate,
    MainnetLockedError,
    ReconciliationResult,
    ReducePositionCommand,
    ReductionCandidate,
    ReductionResult,
)
from perpatrader.domain.orders import OrderIntent
from perpatrader.domain.risk import GateDecision, Network
from perpatrader.infrastructure.db.testnet_execution_repository import (
    positions_from_account_state,
)
from perpatrader.infrastructure.hyperliquid_readonly import HyperliquidMainnetReadOnlyGateway


class MainnetReadOnlyExecutionStore:
    """MAINNET profile: read the real account, refuse every write.

    It holds no database session and no signer, so it cannot persist orders or reach an exchange
    endpoint even by mistake. The kill switch is permanently armed; nothing re-arms it.
    """

    def __init__(self, *, gateway: HyperliquidMainnetReadOnlyGateway) -> None:
        self.gateway = gateway

    async def desk(self, actor_id: str, *, model_profile: str) -> DeskSnapshot:
        state = await asyncio.to_thread(self.gateway.account_state)
        summary = state.get("marginSummary", {})
        return DeskSnapshot(
            network=Network.MAINNET,
            model_profile=model_profile,
            account=DeskAccount(
                equity=Decimal(str(summary.get("accountValue", "0"))),
                available_margin=Decimal(str(state.get("withdrawable", "0"))),
                daily_pnl=Decimal("0"),
                kill_switch_active=True,
                updated_at=datetime.now(UTC),
            ),
            positions=positions_from_account_state(state),
            fills=(),
            open_orders=(),
        )

    async def reconcile(self, actor_id: str) -> ReconciliationResult:
        """Report anything on the account; this desk never traded, so nothing is ours."""
        state, orders = await asyncio.gather(
            asyncio.to_thread(self.gateway.account_state),
            asyncio.to_thread(self.gateway.open_orders),
        )
        positions = positions_from_account_state(state)
        differences = [f"EXTERNAL_MAINNET_POSITION:{item.symbol}" for item in positions]
        differences.extend(f"EXTERNAL_MAINNET_ORDER:{item.get('coin')}" for item in orders)
        return ReconciliationResult(
            healthy=not differences,
            differences=tuple(differences),
            checked_positions=len(positions),
            checked_open_orders=len(orders),
        )

    async def set_kill_switch(
        self, actor_id: str, *, active: bool, flatten_positions: bool = False
    ) -> DeskSnapshot:
        """Arming is a no-op (already locked); re-arming trading is refused."""
        if not active or flatten_positions:
            raise MainnetLockedError
        return await self.desk(actor_id, model_profile="mainnet-read-only")

    async def load_candidate(self, run_id: UUID, actor_id: str) -> NoReturn:
        raise MainnetLockedError

    async def reject(
        self, run_id: UUID, candidate: ExecutionCandidate, command: ApprovalCommand, actor_id: str
    ) -> NoReturn:
        raise MainnetLockedError

    async def execute(
        self,
        run_id: UUID,
        candidate: ExecutionCandidate,
        intent: OrderIntent,
        command: ApprovalCommand,
        gate: GateDecision,
        actor_id: str,
    ) -> ApprovalResult:
        raise MainnetLockedError

    async def load_reduction_candidate(
        self, actor_id: str, symbol: str
    ) -> ReductionCandidate | None:
        raise MainnetLockedError

    async def execute_reduction(
        self,
        candidate: ReductionCandidate,
        intent: OrderIntent,
        command: ReducePositionCommand,
        gate: GateDecision,
        actor_id: str,
    ) -> ReductionResult:
        raise MainnetLockedError
