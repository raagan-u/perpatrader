from datetime import UTC, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Protocol
from uuid import UUID, uuid4

from pydantic import Field

from perpatrader.domain.common import DomainModel
from perpatrader.domain.orders import OrderIntent
from perpatrader.domain.risk import GateDecision, Network, RiskContext, RiskGate, RiskLimits


class ApprovalAction(StrEnum):
    APPROVE = "APPROVE"
    REJECT = "REJECT"


class ApprovalCommand(DomainModel):
    action: ApprovalAction
    notional: Decimal | None = Field(default=None, gt=0)
    reason: str | None = Field(default=None, max_length=1_000)


class ExecutionCandidate(DomainModel):
    intent: OrderIntent
    mark_price: Decimal
    market_available_at: datetime
    daily_pnl: Decimal
    current_position_notional: Decimal = Field(ge=0)
    total_exposure: Decimal = Field(ge=0)
    account_available_at: datetime
    kill_switch_active: bool


class ApprovalResult(DomainModel):
    run_id: UUID
    status: str
    intent: OrderIntent
    gate: GateDecision | None
    order_id: UUID | None
    fill_id: UUID | None
    message: str


class DeskAccount(DomainModel):
    equity: Decimal
    available_margin: Decimal
    daily_pnl: Decimal
    kill_switch_active: bool
    updated_at: datetime


class DeskPosition(DomainModel):
    symbol: str
    side: str
    quantity: Decimal
    entry_price: Decimal
    mark_price: Decimal
    liquidation_price: Decimal
    unrealized_pnl: Decimal
    funding_paid: Decimal
    leverage: int


class DeskFill(DomainModel):
    id: UUID
    run_id: UUID
    symbol: str
    side: str
    price: Decimal
    quantity: Decimal
    fee: Decimal
    filled_at: datetime


class DeskOrder(DomainModel):
    id: UUID
    run_id: UUID
    parent_order_id: UUID | None
    client_order_id: str
    venue_order_id: str | None
    symbol: str
    side: str
    purpose: str
    state: str
    requested_quantity: Decimal
    filled_quantity: Decimal
    limit_price: Decimal | None
    trigger_price: Decimal | None
    reduce_only: bool
    created_at: datetime
    updated_at: datetime


class DeskSnapshot(DomainModel):
    network: Network
    model_profile: str
    account: DeskAccount
    positions: tuple[DeskPosition, ...]
    fills: tuple[DeskFill, ...]
    open_orders: tuple[DeskOrder, ...]


class ExecutionStore(Protocol):
    async def load_candidate(self, run_id: UUID, actor_id: str) -> ExecutionCandidate | None: ...

    async def reject(
        self, run_id: UUID, candidate: ExecutionCandidate, command: ApprovalCommand, actor_id: str
    ) -> ApprovalResult: ...

    async def execute(
        self,
        run_id: UUID,
        candidate: ExecutionCandidate,
        intent: OrderIntent,
        command: ApprovalCommand,
        gate: GateDecision,
        actor_id: str,
    ) -> ApprovalResult: ...

    async def desk(self, actor_id: str, *, model_profile: str) -> DeskSnapshot: ...

    async def set_kill_switch(self, actor_id: str, *, active: bool) -> DeskSnapshot: ...


class ApprovalExecutionService:
    def __init__(self, store: ExecutionStore) -> None:
        self.store = store
        self.gate = RiskGate()

    async def decide(
        self, run_id: UUID, command: ApprovalCommand, *, actor_id: str
    ) -> ApprovalResult | None:
        candidate = await self.store.load_candidate(run_id, actor_id)
        if candidate is None:
            return None
        if command.action is ApprovalAction.REJECT:
            return await self.store.reject(run_id, candidate, command, actor_id)
        intent = candidate.intent
        if command.notional is not None and command.notional != intent.notional:
            if command.notional > intent.notional:
                raise ValueError("approval may reduce size but cannot enlarge the proposal")
            intent = intent.model_copy(
                update={
                    "intent_id": uuid4(),
                    "revision": intent.revision + 1,
                    "notional": command.notional,
                }
            )
        now = datetime.now(UTC)
        limits = RiskLimits(
            network=Network.PAPER,
            allowed_symbols=frozenset({"BTC", "ETH", "SOL"}),
            max_order_notional=Decimal("5000"),
            max_position_notional=Decimal("10000"),
            max_total_exposure=Decimal("25000"),
            max_leverage=3,
            max_daily_loss=Decimal("2000"),
            max_price_deviation_bps=Decimal("50"),
            market_max_age_seconds=300,
            account_max_age_seconds=300,
        )
        gate = self.gate.evaluate(
            intent=intent,
            context=RiskContext(
                as_of=now,
                network=Network.PAPER,
                mark_price=candidate.mark_price,
                market_available_at=candidate.market_available_at,
                account_available_at=candidate.account_available_at,
                daily_pnl=candidate.daily_pnl,
                current_position_notional=candidate.current_position_notional,
                total_exposure=candidate.total_exposure,
                kill_switch_active=candidate.kill_switch_active,
                approval_valid=True,
            ),
            limits=limits,
        )
        return await self.store.execute(run_id, candidate, intent, command, gate, actor_id)
