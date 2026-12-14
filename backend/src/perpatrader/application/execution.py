import logging
from datetime import UTC, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Protocol
from uuid import UUID, uuid4

from pydantic import Field

from perpatrader.application.alerts import Alerter, AlertKind, notify
from perpatrader.domain.common import DomainModel
from perpatrader.domain.orders import (
    OrderIntent,
    OrderType,
    Side,
    TimeInForce,
    marketable_exit_price,
)
from perpatrader.domain.risk import GateDecision, Network, RiskContext, RiskGate, RiskLimits
from perpatrader.observability import log_event

logger = logging.getLogger(__name__)


class MainnetLockedError(ValueError):
    """Raised for every write attempted while the MAINNET profile is read-only and locked."""

    def __init__(self) -> None:
        super().__init__(
            "MAINNET is locked: this profile reads the account but refuses to trade. "
            "No signing key is loaded and no unlock path exists in this build."
        )


class ApprovalAction(StrEnum):
    APPROVE = "APPROVE"
    REJECT = "REJECT"


class ApprovalCommand(DomainModel):
    action: ApprovalAction
    notional: Decimal | None = Field(default=None, gt=0)
    reason: str | None = Field(default=None, max_length=1_000)


class ReducePositionCommand(DomainModel):
    fraction: Decimal = Field(gt=0, le=1)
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


class ReductionCandidate(DomainModel):
    run_id: UUID
    entry_order_id: UUID
    symbol: str
    side: str
    quantity: Decimal = Field(gt=0)
    entry_price: Decimal = Field(gt=0)
    mark_price: Decimal = Field(gt=0)
    leverage: int = Field(ge=1)
    market_available_at: datetime
    account_available_at: datetime
    daily_pnl: Decimal
    total_exposure: Decimal = Field(ge=0)
    kill_switch_active: bool


class ApprovalResult(DomainModel):
    run_id: UUID
    status: str
    intent: OrderIntent
    gate: GateDecision | None
    order_id: UUID | None
    fill_id: UUID | None
    message: str


class ReductionResult(DomainModel):
    status: str
    order_id: UUID | None
    fill_id: UUID | None
    closed_quantity: Decimal
    remaining_quantity: Decimal
    realized_pnl: Decimal
    fee: Decimal
    gate: GateDecision
    message: str


class ReconciliationResult(DomainModel):
    healthy: bool
    differences: tuple[str, ...]
    checked_positions: int
    checked_open_orders: int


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

    async def set_kill_switch(
        self, actor_id: str, *, active: bool, flatten_positions: bool = False
    ) -> DeskSnapshot: ...

    async def load_reduction_candidate(
        self, actor_id: str, symbol: str
    ) -> ReductionCandidate | None: ...

    async def execute_reduction(
        self,
        candidate: ReductionCandidate,
        intent: OrderIntent,
        command: ReducePositionCommand,
        gate: GateDecision,
        actor_id: str,
    ) -> ReductionResult: ...

    async def reconcile(self, actor_id: str) -> ReconciliationResult: ...


class ApprovalExecutionService:
    """Turn trader actions into gated PAPER or TESTNET execution-store calls."""

    def __init__(
        self,
        store: ExecutionStore,
        *,
        network: Network = Network.PAPER,
        alerter: Alerter | None = None,
    ) -> None:
        self.store = store
        self.alerter = alerter
        self.network = network
        self.gate = RiskGate()

    async def decide(
        self, run_id: UUID, command: ApprovalCommand, *, actor_id: str
    ) -> ApprovalResult | None:
        """Reject directly, or resize down and gate the newest execution candidate."""
        self._refuse_when_mainnet()
        candidate = await self.store.load_candidate(run_id, actor_id)
        if candidate is None:
            return None
        if command.action is ApprovalAction.REJECT:
            result = await self.store.reject(run_id, candidate, command, actor_id)
            log_event(
                logger,
                "approval_rejected",
                run_id=str(run_id),
                actor_id=actor_id,
                network=self.network.value,
                status=result.status,
            )
            return result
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
        limits = self._limits()
        gate = self.gate.evaluate(
            intent=intent,
            context=RiskContext(
                as_of=now,
                network=self.network,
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
        result = await self.store.execute(run_id, candidate, intent, command, gate, actor_id)
        log_event(
            logger,
            "gate_decision_completed",
            run_id=str(run_id),
            order_id=str(result.order_id) if result.order_id is not None else None,
            actor_id=actor_id,
            network=self.network.value,
            gate_passed=gate.passed,
            status=result.status,
        )
        await self._alert_execution(run_id, intent, gate, result)
        return result

    async def _alert_execution(
        self, run_id: UUID, intent: OrderIntent, gate: GateDecision, result: ApprovalResult
    ) -> None:
        if not gate.passed:
            await notify(
                self.alerter,
                AlertKind.GATE_REJECTION,
                network=self.network.value,
                message=f"run {run_id} {intent.symbol} {intent.side.value}: {result.message}",
            )
        elif result.fill_id is not None:
            await notify(
                self.alerter,
                AlertKind.FILL,
                network=self.network.value,
                message=(
                    f"run {run_id} {intent.symbol} {intent.side.value} "
                    f"notional {intent.notional} filled (order {result.order_id})"
                ),
            )

    async def set_kill_switch(
        self, actor_id: str, *, active: bool, flatten: bool, source: str | None = None
    ) -> DeskSnapshot:
        """Toggle the kill switch through the store and report the change on the alert channel."""
        snapshot = await self.store.set_kill_switch(
            actor_id, active=active, flatten_positions=flatten
        )
        await notify(
            self.alerter,
            AlertKind.KILL_SWITCH,
            network=self.network.value,
            message=(
                f"kill switch {'ARMED' if active else 're-armed'}"
                f"{' with flatten' if flatten else ''} by {source or actor_id}"
            ),
        )
        return snapshot

    async def reduce_position(
        self,
        symbol: str,
        command: ReducePositionCommand,
        *,
        actor_id: str,
    ) -> ReductionResult | None:
        """Build and gate a fresh reduce-only intent for the requested position fraction."""
        self._refuse_when_mainnet()
        candidate = await self.store.load_reduction_candidate(actor_id, symbol.upper())
        if candidate is None:
            return None
        close_quantity = candidate.quantity * command.fraction
        is_long = candidate.side == "LONG"
        side = Side.SELL if is_long else Side.BUY
        mark = candidate.mark_price
        limit_price = marketable_exit_price(side, mark)
        intent = OrderIntent(
            intent_id=uuid4(),
            revision=1,
            created_at=datetime.now(UTC),
            symbol=candidate.symbol,
            side=side,
            notional=close_quantity * limit_price,  # keeps notional / limit == close_quantity
            order_type=OrderType.LIMIT,
            limit_price=limit_price,
            leverage=candidate.leverage,
            stop_loss=mark * (Decimal("1.02") if side is Side.SELL else Decimal("0.98")),
            take_profit=mark * (Decimal("0.98") if side is Side.SELL else Decimal("1.02")),
            reduce_only=True,
            time_in_force=TimeInForce.IOC,
            thesis="Trader-requested reduce-only position close.",
            invalidation_condition="Reduction is cancelled if deterministic checks reject it.",
        )
        now = datetime.now(UTC)
        gate = self.gate.evaluate(
            intent=intent,
            context=RiskContext(
                as_of=now,
                network=self.network,
                mark_price=mark,
                market_available_at=candidate.market_available_at,
                account_available_at=candidate.account_available_at,
                daily_pnl=candidate.daily_pnl,
                current_position_notional=candidate.quantity * mark,
                total_exposure=candidate.total_exposure,
                kill_switch_active=candidate.kill_switch_active,
                approval_valid=True,
            ),
            limits=self._limits(),
        )
        result = await self.store.execute_reduction(candidate, intent, command, gate, actor_id)
        await notify(
            self.alerter,
            AlertKind.FILL if result.fill_id is not None else AlertKind.GATE_REJECTION,
            network=self.network.value,
            message=f"{candidate.symbol} reduce-only: {result.message}",
        )
        return result

    def _refuse_when_mainnet(self) -> None:
        if self.network is Network.MAINNET:
            raise MainnetLockedError

    def _limits(self) -> RiskLimits:
        if self.network is Network.MAINNET:
            # Tighter, separate mainnet limits; unreachable for execution while locked.
            return RiskLimits(
                version="risk-limits-v1-mainnet",
                network=self.network,
                allowed_symbols=frozenset({"BTC", "ETH", "SOL"}),
                max_order_notional=Decimal("500"),
                max_position_notional=Decimal("1000"),
                max_total_exposure=Decimal("2000"),
                max_leverage=1,
                max_daily_loss=Decimal("100"),
                max_price_deviation_bps=Decimal("25"),
                market_max_age_seconds=15,
                account_max_age_seconds=60,
            )
        return RiskLimits(
            version=f"risk-limits-v1-{self.network.value.lower()}",
            network=self.network,
            allowed_symbols=frozenset({"BTC", "ETH", "SOL"}),
            max_order_notional=Decimal("5000"),
            max_position_notional=Decimal("10000"),
            max_total_exposure=Decimal("25000"),
            max_leverage=3,
            max_daily_loss=Decimal("2000"),
            max_price_deviation_bps=Decimal("50"),
            market_max_age_seconds=30,
            account_max_age_seconds=300,
        )

    def limits(self) -> RiskLimits:
        """Expose the active deterministic limits to read-only consumers."""
        return self._limits()
