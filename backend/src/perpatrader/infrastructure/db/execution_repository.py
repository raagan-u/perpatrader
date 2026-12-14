import logging
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from perpatrader.application.execution import (
    ApprovalCommand,
    ApprovalResult,
    DeskAccount,
    DeskFill,
    DeskOrder,
    DeskPosition,
    DeskSnapshot,
    ExecutionCandidate,
    ReconciliationResult,
    ReducePositionCommand,
    ReductionCandidate,
    ReductionResult,
)
from perpatrader.domain.orders import (
    OrderIntent,
    OrderState,
    OrderType,
    Side,
    TimeInForce,
    VenueRules,
    client_order_id,
    normalize_order,
    transition_order,
)
from perpatrader.domain.risk import GateDecision, Network
from perpatrader.infrastructure.db.models import (
    AnalysisRun,
    ApprovalRecord,
    AuditEvent,
    FillRecord,
    GateCheckRecord,
    GateDecisionRecord,
    OrderIntentRecord,
    OrderRecord,
    OrderTransitionRecord,
    PaperAccountRecord,
    PaperPositionRecord,
    PerpMarketSnapshot,
    RunEvent,
)
from perpatrader.observability import log_event

STARTING_EQUITY = Decimal("100000")
TAKER_FEE_RATE = Decimal("0.00035")
logger = logging.getLogger(__name__)
PAPER_RULES = VenueRules(
    tick_size=Decimal("0.1"), lot_size=Decimal("0.00001"), minimum_notional=Decimal("10")
)


class SqlAlchemyExecutionStore:
    """Implement the PAPER ledger behind approval, Desk, reduction, and kill APIs."""

    def __init__(self, session: AsyncSession, *, model_profile: str) -> None:
        self.session = session
        self.model_profile = model_profile

    async def load_candidate(self, run_id: UUID, actor_id: str) -> ExecutionCandidate | None:
        """Load the pending intent with newest market and paper-account risk context."""
        run = await self.session.get(AnalysisRun, run_id)
        if run is None or run.status != "AWAITING_APPROVAL":
            return None
        intent_row = await self.session.scalar(
            select(OrderIntentRecord)
            .where(OrderIntentRecord.run_id == run_id)
            .order_by(OrderIntentRecord.revision.desc())
            .limit(1)
        )
        if intent_row is None:
            return None
        context = await self._latest_market_context(run, intent_row.symbol)
        if context is None:
            return None
        account = await self._account(actor_id, refresh=True)
        positions = (
            await self.session.scalars(
                select(PaperPositionRecord).where(PaperPositionRecord.actor_id == actor_id)
            )
        ).all()
        notionals = {
            position.symbol: abs(position.quantity * position.mark_price) for position in positions
        }
        return ExecutionCandidate(
            intent=_intent(intent_row),
            mark_price=context.mark_price,
            market_available_at=context.available_at,
            daily_pnl=account.daily_pnl,
            current_position_notional=notionals.get(intent_row.symbol, Decimal("0")),
            total_exposure=sum(notionals.values(), start=Decimal("0")),
            account_available_at=account.updated_at,
            kill_switch_active=account.kill_switch_active,
        )

    async def reject(
        self,
        run_id: UUID,
        candidate: ExecutionCandidate,
        command: ApprovalCommand,
        actor_id: str,
    ) -> ApprovalResult:
        """Persist a terminal trader rejection without invoking gate or venue logic."""
        run = await self._locked_run(run_id)
        approval = ApprovalRecord(
            run_id=run_id,
            intent_id=candidate.intent.intent_id,
            intent_revision=candidate.intent.revision,
            action="REJECT",
            actor_id=actor_id,
            reason=command.reason,
            expires_at=datetime.now(UTC) + timedelta(minutes=5),
        )
        run.status = "REJECTED"
        run.proposal_disposition = "REJECTED"
        payload = {"action": "REJECT", "reason": command.reason}
        self.session.add_all(
            [
                approval,
                RunEvent(run_id=run_id, event_type="APPROVAL_REJECTED", payload=payload),
                _audit(actor_id, "APPROVAL_REJECTED", run_id, payload),
            ]
        )
        await self.session.commit()
        return ApprovalResult(
            run_id=run_id,
            status=run.status,
            intent=candidate.intent,
            gate=None,
            order_id=None,
            fill_id=None,
            message="Proposal rejected by trader.",
        )

    async def execute(
        self,
        run_id: UUID,
        candidate: ExecutionCandidate,
        intent: OrderIntent,
        command: ApprovalCommand,
        gate: GateDecision,
        actor_id: str,
    ) -> ApprovalResult:
        """Persist approval/gate and simulate an auditable PAPER entry lifecycle."""
        run = await self._locked_run(run_id)
        if intent.intent_id != candidate.intent.intent_id:
            self.session.add(_intent_record(run_id, intent))
            # Flush the immutable revision before approval/gate rows reference it.
            await self.session.flush()
        approval = ApprovalRecord(
            run_id=run_id,
            intent_id=intent.intent_id,
            intent_revision=intent.revision,
            action="EDIT_SIZE" if intent.revision != candidate.intent.revision else "APPROVE",
            approved_notional=intent.notional,
            actor_id=actor_id,
            reason=command.reason,
            expires_at=datetime.now(UTC) + timedelta(minutes=5),
        )
        gate_row = GateDecisionRecord(
            run_id=run_id,
            intent_id=intent.intent_id,
            limits_version=gate.limits_version,
            passed=gate.passed,
        )
        self.session.add_all([approval, gate_row])
        await self.session.flush()
        self.session.add_all(
            GateCheckRecord(
                gate_decision_id=gate_row.id,
                code=check.code.value,
                passed=check.passed,
                observed=check.observed,
                limit_value=check.limit,
                message=check.message,
            )
            for check in gate.checks
        )
        order_id: UUID | None = None
        fill_id: UUID | None = None
        event_type = "GATE_REJECTED"
        message = "Risk gate rejected the approved proposal."
        if gate.passed:
            normalized = normalize_order(intent=intent, rules=PAPER_RULES)
            order = OrderRecord(
                id=uuid4(),
                run_id=run_id,
                intent_id=intent.intent_id,
                parent_order_id=None,
                actor_id=actor_id,
                network=Network.PAPER.value,
                state=OrderState.INTENT.value,
                purpose="ENTRY",
                client_order_id=client_order_id(intent=intent, network=Network.PAPER),
                venue_order_id=f"paper-{uuid4()}",
                requested_quantity=normalized.quantity,
                filled_quantity=Decimal("0"),
                average_fill_price=None,
                trigger_price=None,
                submitted_payload=intent.model_dump(mode="json"),
            )
            self.session.add(order)
            await self.session.flush()
            self._record_initial_state(order)
            self._transition(order, OrderState.CHECKED, reason="risk_gate_passed")
            self._transition(order, OrderState.SUBMITTED, reason="paper_venue_submitted")
            self._transition(order, OrderState.ACKNOWLEDGED, reason="paper_venue_acknowledged")
            self._record_latency(order, candidate.market_available_at)

            first_quantity = normalized.quantity / Decimal("2")
            second_quantity = normalized.quantity - first_quantity
            first_fill = self._fill(order, intent, first_quantity, normalized.price)
            order.filled_quantity = first_quantity
            order.average_fill_price = normalized.price
            self._transition(
                order,
                OrderState.PARTIALLY_FILLED,
                reason="paper_partial_fill",
                payload={"filled_quantity": str(first_quantity)},
            )
            second_fill = self._fill(order, intent, second_quantity, normalized.price)
            order.filled_quantity = normalized.quantity
            self._transition(
                order,
                OrderState.FILLED,
                reason="paper_final_fill",
                payload={"filled_quantity": str(normalized.quantity)},
            )
            fee = first_fill.fee + second_fill.fee
            account = await self._account(actor_id, refresh=False)
            account.available_margin -= normalized.notional / Decimal(intent.leverage)
            account.equity -= fee
            account.updated_at = datetime.now(UTC)
            liquidation = intent.limit_price * (
                Decimal("0.55") if intent.side is Side.BUY else Decimal("1.45")
            )
            await self.session.execute(
                insert(PaperPositionRecord)
                .values(
                    id=uuid4(),
                    actor_id=actor_id,
                    symbol=intent.symbol,
                    side="LONG" if intent.side is Side.BUY else "SHORT",
                    quantity=normalized.quantity,
                    entry_price=normalized.price,
                    mark_price=candidate.mark_price,
                    liquidation_price=liquidation,
                    unrealized_pnl=Decimal("0"),
                    funding_paid=Decimal("0"),
                    leverage=intent.leverage,
                    updated_at=datetime.now(UTC),
                )
                .on_conflict_do_update(
                    constraint="uq_paper_position_actor_symbol",
                    set_={
                        "side": "LONG" if intent.side is Side.BUY else "SHORT",
                        "quantity": normalized.quantity,
                        "entry_price": normalized.price,
                        "mark_price": candidate.mark_price,
                        "liquidation_price": liquidation,
                        "unrealized_pnl": Decimal("0"),
                        "leverage": intent.leverage,
                        "updated_at": datetime.now(UTC),
                    },
                )
            )
            self.session.add_all([first_fill, second_fill])
            stop = OrderRecord(
                id=uuid4(),
                run_id=run_id,
                intent_id=intent.intent_id,
                parent_order_id=order.id,
                actor_id=actor_id,
                network=Network.PAPER.value,
                state=OrderState.INTENT.value,
                purpose="STOP",
                client_order_id=f"{order.client_order_id}-stop",
                venue_order_id=f"paper-stop-{uuid4()}",
                requested_quantity=normalized.quantity,
                filled_quantity=Decimal("0"),
                average_fill_price=None,
                trigger_price=intent.stop_loss,
                submitted_payload={
                    "symbol": intent.symbol,
                    "side": Side.SELL.value if intent.side is Side.BUY else Side.BUY.value,
                    "reduce_only": True,
                    "trigger_price": str(intent.stop_loss),
                },
            )
            self.session.add(stop)
            await self.session.flush()
            self._record_initial_state(stop)
            self._transition(stop, OrderState.CHECKED, reason="protective_stop_validated")
            self._transition(stop, OrderState.SUBMITTED, reason="paper_stop_submitted")
            self._transition(stop, OrderState.ACKNOWLEDGED, reason="paper_stop_resting")

            order_id, fill_id = order.id, second_fill.id
            run.status = "FILLED"
            run.proposal_disposition = "EXECUTED"
            event_type = "PAPER_ORDER_FILLED"
            message = "Approved proposal passed every gate check and filled on paper."
        else:
            run.status = "GATE_REJECTED"
            run.proposal_disposition = "GATE_REJECTED"
        payload: dict[str, Any] = {
            "status": run.status,
            "gate": gate.model_dump(mode="json"),
            "intent": intent.model_dump(mode="json"),
            "order_id": str(order_id) if order_id else None,
            "fill_id": str(fill_id) if fill_id else None,
            "execution_mark_price": str(candidate.mark_price),
            "market_available_at": candidate.market_available_at.isoformat(),
        }
        self.session.add_all(
            [
                RunEvent(run_id=run_id, event_type=event_type, payload=payload),
                _audit(actor_id, event_type, run_id, payload),
            ]
        )
        await self.session.commit()
        return ApprovalResult(
            run_id=run_id,
            status=run.status,
            intent=intent,
            gate=gate,
            order_id=order_id,
            fill_id=fill_id,
            message=message,
        )

    async def _latest_market_context(
        self, run: AnalysisRun, symbol: str
    ) -> PerpMarketSnapshot | None:
        return await self.session.scalar(
            select(PerpMarketSnapshot)
            .where(
                PerpMarketSnapshot.network == run.analysis_network,
                PerpMarketSnapshot.symbol == symbol,
                PerpMarketSnapshot.available_at <= datetime.now(UTC),
            )
            .order_by(PerpMarketSnapshot.available_at.desc())
            .limit(1)
        )

    async def desk(self, actor_id: str, *, model_profile: str) -> DeskSnapshot:
        """Refresh marks and stops, then return the ledger consumed by Desk."""
        account = await self._account(actor_id, refresh=False)
        await self._refresh_positions(actor_id, account)
        positions = (
            await self.session.scalars(
                select(PaperPositionRecord)
                .where(PaperPositionRecord.actor_id == actor_id)
                .order_by(PaperPositionRecord.symbol)
            )
        ).all()
        fills = (
            await self.session.scalars(
                select(FillRecord).order_by(FillRecord.filled_at.desc()).limit(50)
            )
        ).all()
        open_orders = (
            await self.session.scalars(
                select(OrderRecord)
                .where(
                    OrderRecord.actor_id == actor_id,
                    OrderRecord.state.in_(
                        (OrderState.ACKNOWLEDGED.value, OrderState.PARTIALLY_FILLED.value)
                    ),
                )
                .order_by(OrderRecord.created_at)
            )
        ).all()
        return DeskSnapshot(
            network=Network.PAPER,
            model_profile=model_profile,
            account=DeskAccount(
                equity=account.equity
                + sum((row.unrealized_pnl for row in positions), start=Decimal("0")),
                available_margin=account.available_margin,
                daily_pnl=account.daily_pnl
                + sum((row.unrealized_pnl for row in positions), start=Decimal("0")),
                kill_switch_active=account.kill_switch_active,
                updated_at=account.updated_at,
            ),
            positions=tuple(
                DeskPosition(
                    symbol=row.symbol,
                    side=row.side,
                    quantity=row.quantity,
                    entry_price=row.entry_price,
                    mark_price=row.mark_price,
                    liquidation_price=row.liquidation_price,
                    unrealized_pnl=row.unrealized_pnl,
                    funding_paid=row.funding_paid,
                    leverage=row.leverage,
                )
                for row in positions
            ),
            fills=tuple(
                DeskFill(
                    id=row.id,
                    run_id=row.run_id,
                    symbol=row.symbol,
                    side=row.side,
                    price=row.price,
                    quantity=row.quantity,
                    fee=row.fee,
                    filled_at=row.filled_at,
                )
                for row in fills
            ),
            open_orders=tuple(self._desk_order(row) for row in open_orders),
        )

    async def load_reduction_candidate(
        self, actor_id: str, symbol: str
    ) -> ReductionCandidate | None:
        """Return the position and entry identity needed to build a safe PAPER exit."""
        position = await self.session.scalar(
            select(PaperPositionRecord)
            .where(
                PaperPositionRecord.actor_id == actor_id,
                PaperPositionRecord.symbol == symbol,
            )
            .with_for_update()
        )
        if position is None:
            return None
        entry = await self.session.scalar(
            select(OrderRecord)
            .where(
                OrderRecord.actor_id == actor_id,
                OrderRecord.purpose == "ENTRY",
                OrderRecord.state == OrderState.FILLED.value,
                OrderRecord.submitted_payload["symbol"].as_string() == symbol,
            )
            .order_by(OrderRecord.created_at.desc())
            .limit(1)
        )
        if entry is None:
            return None
        account = await self._account(actor_id, refresh=True)
        positions = (
            await self.session.scalars(
                select(PaperPositionRecord).where(PaperPositionRecord.actor_id == actor_id)
            )
        ).all()
        total_exposure = sum(
            (abs(item.quantity * item.mark_price) for item in positions), start=Decimal("0")
        )
        return ReductionCandidate(
            run_id=entry.run_id,
            entry_order_id=entry.id,
            symbol=position.symbol,
            side=position.side,
            quantity=position.quantity,
            entry_price=position.entry_price,
            mark_price=position.mark_price,
            leverage=position.leverage,
            market_available_at=position.updated_at,
            account_available_at=account.updated_at,
            daily_pnl=account.daily_pnl,
            total_exposure=total_exposure,
            kill_switch_active=account.kill_switch_active,
        )

    async def execute_reduction(
        self,
        candidate: ReductionCandidate,
        intent: OrderIntent,
        command: ReducePositionCommand,
        gate: GateDecision,
        actor_id: str,
    ) -> ReductionResult:
        """Apply a gated PAPER close and resize or cancel its protective stop."""
        position = await self.session.scalar(
            select(PaperPositionRecord)
            .where(
                PaperPositionRecord.actor_id == actor_id,
                PaperPositionRecord.symbol == candidate.symbol,
            )
            .with_for_update()
        )
        if position is None:
            raise ValueError("position no longer exists")
        self.session.add(_intent_record(candidate.run_id, intent))
        await self.session.flush()
        approval = ApprovalRecord(
            run_id=candidate.run_id,
            intent_id=intent.intent_id,
            intent_revision=intent.revision,
            action="APPROVE",
            approved_notional=intent.notional,
            actor_id=actor_id,
            reason=command.reason,
            expires_at=datetime.now(UTC) + timedelta(minutes=5),
        )
        gate_row = GateDecisionRecord(
            run_id=candidate.run_id,
            intent_id=intent.intent_id,
            limits_version=gate.limits_version,
            passed=gate.passed,
        )
        self.session.add_all([approval, gate_row])
        await self.session.flush()
        self.session.add_all(
            GateCheckRecord(
                gate_decision_id=gate_row.id,
                code=check.code.value,
                passed=check.passed,
                observed=check.observed,
                limit_value=check.limit,
                message=check.message,
            )
            for check in gate.checks
        )
        if not gate.passed:
            await self.session.commit()
            return ReductionResult(
                status="GATE_REJECTED",
                order_id=None,
                fill_id=None,
                closed_quantity=Decimal("0"),
                remaining_quantity=position.quantity,
                realized_pnl=Decimal("0"),
                fee=Decimal("0"),
                gate=gate,
                message="Risk gate rejected the reduce-only order.",
            )

        normalized = normalize_order(intent=intent, rules=PAPER_RULES)
        close_quantity = (
            position.quantity
            if command.fraction == Decimal("1")
            else min(normalized.quantity, position.quantity)
        )
        order = OrderRecord(
            id=uuid4(),
            run_id=candidate.run_id,
            intent_id=intent.intent_id,
            parent_order_id=candidate.entry_order_id,
            actor_id=actor_id,
            network=Network.PAPER.value,
            state=OrderState.INTENT.value,
            purpose="REDUCE",
            client_order_id=client_order_id(intent=intent, network=Network.PAPER),
            venue_order_id=f"paper-reduce-{uuid4()}",
            requested_quantity=close_quantity,
            filled_quantity=Decimal("0"),
            average_fill_price=None,
            trigger_price=None,
            submitted_payload=intent.model_dump(mode="json"),
        )
        self.session.add(order)
        await self.session.flush()
        self._record_initial_state(order)
        self._transition(order, OrderState.CHECKED, reason="reduce_only_gate_passed")
        self._transition(order, OrderState.SUBMITTED, reason="paper_reduce_submitted")
        self._transition(order, OrderState.ACKNOWLEDGED, reason="paper_reduce_acknowledged")
        self._record_latency(order, candidate.market_available_at)
        fill = self._fill(order, intent, close_quantity, normalized.price)
        self.session.add(fill)
        order.filled_quantity = close_quantity
        order.average_fill_price = normalized.price
        self._transition(order, OrderState.FILLED, reason="paper_reduce_filled")

        if position.side == "LONG":
            realized_pnl = (normalized.price - position.entry_price) * close_quantity
        else:
            realized_pnl = (position.entry_price - normalized.price) * close_quantity
        fee = fill.fee
        remaining = position.quantity - close_quantity
        account = await self._account(actor_id, refresh=False)
        account.available_margin += (
            position.entry_price * close_quantity / Decimal(position.leverage)
        )
        account.equity += realized_pnl - fee
        account.daily_pnl += realized_pnl - fee
        account.updated_at = datetime.now(UTC)

        stop = await self.session.scalar(
            select(OrderRecord)
            .where(
                OrderRecord.parent_order_id == candidate.entry_order_id,
                OrderRecord.purpose == "STOP",
                OrderRecord.state == OrderState.ACKNOWLEDGED.value,
            )
            .with_for_update()
        )
        if remaining <= 0:
            if stop is not None:
                self._transition(stop, OrderState.CANCELLED, reason="position_fully_closed")
            await self.session.delete(position)
            remaining = Decimal("0")
        else:
            position.quantity = remaining
            position.unrealized_pnl = (
                (position.mark_price - position.entry_price) * remaining
                if position.side == "LONG"
                else (position.entry_price - position.mark_price) * remaining
            )
            position.updated_at = datetime.now(UTC)
            if stop is not None:
                stop.requested_quantity = remaining
                stop.submitted_payload = {**stop.submitted_payload, "quantity": str(remaining)}
                stop.updated_at = datetime.now(UTC)

        payload: dict[str, Any] = {
            "symbol": candidate.symbol,
            "order_id": str(order.id),
            "closed_quantity": str(close_quantity),
            "remaining_quantity": str(remaining),
            "realized_pnl": str(realized_pnl),
            "fee": str(fee),
        }
        self.session.add_all(
            [
                RunEvent(
                    run_id=candidate.run_id,
                    event_type="PAPER_POSITION_REDUCED",
                    payload=payload,
                ),
                _audit(actor_id, "PAPER_POSITION_REDUCED", candidate.run_id, payload),
            ]
        )
        await self.session.commit()
        return ReductionResult(
            status="FILLED",
            order_id=order.id,
            fill_id=fill.id,
            closed_quantity=close_quantity,
            remaining_quantity=remaining,
            realized_pnl=realized_pnl,
            fee=fee,
            gate=gate,
            message="Reduce-only paper order filled.",
        )

    async def reconcile(self, actor_id: str) -> ReconciliationResult:
        """Report paper positions without protection and protection without positions."""
        positions = (
            await self.session.scalars(
                select(PaperPositionRecord).where(PaperPositionRecord.actor_id == actor_id)
            )
        ).all()
        open_orders = (
            await self.session.scalars(
                select(OrderRecord).where(
                    OrderRecord.actor_id == actor_id,
                    OrderRecord.state.in_(
                        (OrderState.ACKNOWLEDGED.value, OrderState.PARTIALLY_FILLED.value)
                    ),
                )
            )
        ).all()
        position_symbols = {position.symbol for position in positions}
        protected_symbols = {
            str(order.submitted_payload.get("symbol"))
            for order in open_orders
            if order.purpose == "STOP"
        }
        differences = [
            f"UNPROTECTED_POSITION:{symbol}"
            for symbol in sorted(position_symbols - protected_symbols)
        ]
        differences.extend(
            f"ORPHAN_STOP:{symbol}" for symbol in sorted(protected_symbols - position_symbols)
        )
        return ReconciliationResult(
            healthy=not differences,
            differences=tuple(differences),
            checked_positions=len(positions),
            checked_open_orders=len(open_orders),
        )

    async def _refresh_positions(self, actor_id: str, account: PaperAccountRecord) -> None:
        positions = (
            await self.session.scalars(
                select(PaperPositionRecord)
                .where(PaperPositionRecord.actor_id == actor_id)
                .with_for_update()
            )
        ).all()
        changed = False
        for position in positions:
            market = await self.session.scalar(
                select(PerpMarketSnapshot)
                .where(
                    PerpMarketSnapshot.network == "MAINNET",
                    PerpMarketSnapshot.symbol == position.symbol,
                )
                .order_by(PerpMarketSnapshot.available_at.desc())
                .limit(1)
            )
            if market is None:
                continue
            now = datetime.now(UTC)
            elapsed_hours = Decimal(str(max((now - position.updated_at).total_seconds(), 0) / 3600))
            funding_delta = (
                abs(position.quantity * market.mark_price) * market.funding_rate * elapsed_hours
            )
            if position.side == "SHORT":
                funding_delta = -funding_delta
            position.funding_paid += funding_delta
            account.equity -= funding_delta
            account.daily_pnl -= funding_delta
            position.mark_price = market.mark_price
            position.unrealized_pnl = (
                (market.mark_price - position.entry_price) * position.quantity
                if position.side == "LONG"
                else (position.entry_price - market.mark_price) * position.quantity
            )
            position.updated_at = now
            changed = True

            stop = await self.session.scalar(
                select(OrderRecord)
                .where(
                    OrderRecord.actor_id == actor_id,
                    OrderRecord.purpose == "STOP",
                    OrderRecord.state == OrderState.ACKNOWLEDGED.value,
                    OrderRecord.submitted_payload["symbol"].as_string() == position.symbol,
                )
                .order_by(OrderRecord.created_at.desc())
                .limit(1)
                .with_for_update()
            )
            if stop is None or stop.trigger_price is None:
                continue
            triggered = (position.side == "LONG" and market.mark_price <= stop.trigger_price) or (
                position.side == "SHORT" and market.mark_price >= stop.trigger_price
            )
            if not triggered:
                continue

            await self._fill_stop(
                actor_id,
                position,
                stop,
                account,
                price=market.mark_price,
                reason="protective_stop_triggered",
                event_type="PAPER_STOP_TRIGGERED",
            )

        if changed:
            account.updated_at = datetime.now(UTC)
            await self.session.commit()

    async def set_kill_switch(
        self,
        actor_id: str,
        *,
        active: bool,
        flatten_positions: bool = False,
    ) -> DeskSnapshot:
        """Block entries, cancel increases, optionally flatten, and return fresh Desk state."""
        account = await self._account(actor_id, refresh=False)
        await self._refresh_positions(actor_id, account)
        account.kill_switch_active = active
        account.updated_at = datetime.now(UTC)
        cancelled = 0
        flattened = 0
        flatten_failures: list[str] = []
        if active:
            open_increase_orders = (
                await self.session.scalars(
                    select(OrderRecord).where(
                        OrderRecord.actor_id == actor_id,
                        OrderRecord.purpose == "ENTRY",
                        OrderRecord.state.in_(
                            (OrderState.ACKNOWLEDGED.value, OrderState.PARTIALLY_FILLED.value)
                        ),
                    )
                )
            ).all()
            for order in open_increase_orders:
                self._transition(order, OrderState.CANCELLED, reason="kill_switch_activated")
                cancelled += 1
            if flatten_positions:
                positions = (
                    await self.session.scalars(
                        select(PaperPositionRecord)
                        .where(PaperPositionRecord.actor_id == actor_id)
                        .with_for_update()
                    )
                ).all()
                for position in positions:
                    stop = await self.session.scalar(
                        select(OrderRecord)
                        .where(
                            OrderRecord.actor_id == actor_id,
                            OrderRecord.purpose == "STOP",
                            OrderRecord.state == OrderState.ACKNOWLEDGED.value,
                            OrderRecord.submitted_payload["symbol"].as_string() == position.symbol,
                        )
                        .order_by(OrderRecord.created_at.desc())
                        .limit(1)
                        .with_for_update()
                    )
                    if stop is None:
                        flatten_failures.append(position.symbol)
                        continue
                    await self._fill_stop(
                        actor_id,
                        position,
                        stop,
                        account,
                        price=position.mark_price,
                        reason="kill_switch_flatten",
                        event_type="PAPER_KILL_FLATTENED",
                    )
                    flattened += 1
        self.session.add(
            AuditEvent(
                actor_id=actor_id,
                action="KILL_SWITCH_CHANGED",
                resource_type="paper_account",
                resource_id=actor_id,
                payload={
                    "active": active,
                    "cancelled_increase_orders": cancelled,
                    "flatten_requested": flatten_positions,
                    "flattened_positions": flattened,
                    "flatten_failures": flatten_failures,
                },
            )
        )
        await self.session.commit()
        return await self.desk(actor_id, model_profile=self.model_profile)

    async def _fill_stop(
        self,
        actor_id: str,
        position: PaperPositionRecord,
        stop: OrderRecord,
        account: PaperAccountRecord,
        *,
        price: Decimal,
        reason: str,
        event_type: str,
    ) -> None:
        close_side = Side.SELL if position.side == "LONG" else Side.BUY
        stop_intent = OrderIntent(
            intent_id=stop.intent_id,
            revision=1,
            created_at=stop.created_at,
            symbol=position.symbol,
            side=close_side,
            notional=position.quantity * price,
            order_type=OrderType.LIMIT,
            limit_price=price,
            leverage=position.leverage,
            stop_loss=None,
            take_profit=price,
            reduce_only=True,
            time_in_force=TimeInForce.IOC,
            thesis="Pre-authorized reduce-only protection.",
            invalidation_condition="The position has already been flattened.",
        )
        fill = self._fill(stop, stop_intent, position.quantity, price)
        self.session.add(fill)
        stop.filled_quantity = position.quantity
        stop.average_fill_price = price
        self._transition(
            stop,
            OrderState.FILLED,
            reason=reason,
            payload={"fill_price": str(price)},
        )
        realized = (
            (price - position.entry_price) * position.quantity
            if position.side == "LONG"
            else (position.entry_price - price) * position.quantity
        )
        account.available_margin += (
            position.entry_price * position.quantity / Decimal(position.leverage)
        )
        account.equity += realized - fill.fee
        account.daily_pnl += realized - fill.fee
        account.updated_at = datetime.now(UTC)
        payload: dict[str, Any] = {
            "symbol": position.symbol,
            "order_id": str(stop.id),
            "fill_id": str(fill.id),
            "trigger_price": str(stop.trigger_price),
            "fill_price": str(price),
            "realized_pnl": str(realized),
        }
        self.session.add_all(
            [
                RunEvent(run_id=stop.run_id, event_type=event_type, payload=payload),
                _audit(actor_id, event_type, stop.run_id, payload),
            ]
        )
        await self.session.delete(position)

    def _record_initial_state(self, order: OrderRecord) -> None:
        self.session.add(
            OrderTransitionRecord(
                order_id=order.id,
                from_state=None,
                to_state=OrderState.INTENT.value,
                reason="intent_accepted",
                payload={},
            )
        )
        log_event(
            logger,
            "order_transition",
            run_id=str(order.run_id),
            order_id=str(order.id),
            client_order_id=order.client_order_id,
            network=order.network,
            from_state=None,
            to_state=OrderState.INTENT.value,
            reason="intent_accepted",
        )

    @staticmethod
    def _record_latency(order: OrderRecord, market_data_at: datetime) -> None:
        """Stamp ms from the market observation the gate used to the venue acknowledgement."""
        acknowledged_at = datetime.now(UTC)
        order.market_data_at = market_data_at
        order.latency_ms = max(0, round((acknowledged_at - market_data_at).total_seconds() * 1_000))

    def _transition(
        self,
        order: OrderRecord,
        target: OrderState,
        *,
        reason: str,
        payload: dict[str, Any] | None = None,
    ) -> None:
        current = OrderState(order.state)
        transition_order(current, target)
        order.state = target.value
        order.updated_at = datetime.now(UTC)
        self.session.add(
            OrderTransitionRecord(
                order_id=order.id,
                from_state=current.value,
                to_state=target.value,
                reason=reason,
                payload=payload or {},
            )
        )
        log_event(
            logger,
            "order_transition",
            run_id=str(order.run_id),
            order_id=str(order.id),
            client_order_id=order.client_order_id,
            venue_order_id=order.venue_order_id,
            network=order.network,
            from_state=current.value,
            to_state=target.value,
            reason=reason,
        )

    @staticmethod
    def _fill(
        order: OrderRecord,
        intent: OrderIntent,
        quantity: Decimal,
        price: Decimal,
    ) -> FillRecord:
        return FillRecord(
            id=uuid4(),
            order_id=order.id,
            run_id=order.run_id,
            symbol=intent.symbol,
            side=intent.side.value,
            price=price,
            quantity=quantity,
            fee=price * quantity * TAKER_FEE_RATE,
            filled_at=datetime.now(UTC),
        )

    @staticmethod
    def _desk_order(row: OrderRecord) -> DeskOrder:
        payload = row.submitted_payload
        return DeskOrder(
            id=row.id,
            run_id=row.run_id,
            parent_order_id=row.parent_order_id,
            client_order_id=row.client_order_id,
            venue_order_id=row.venue_order_id,
            symbol=str(payload.get("symbol", "UNKNOWN")),
            side=str(payload.get("side", "UNKNOWN")),
            purpose=row.purpose,
            state=row.state,
            requested_quantity=row.requested_quantity,
            filled_quantity=row.filled_quantity,
            limit_price=(
                Decimal(str(payload["limit_price"])) if payload.get("limit_price") else None
            ),
            trigger_price=row.trigger_price,
            reduce_only=bool(payload.get("reduce_only", False)),
            created_at=row.created_at,
            updated_at=row.updated_at,
        )

    async def _account(self, actor_id: str, *, refresh: bool) -> PaperAccountRecord:
        account = await self.session.get(PaperAccountRecord, actor_id)
        now = datetime.now(UTC)
        if account is None:
            account = PaperAccountRecord(
                actor_id=actor_id,
                equity=STARTING_EQUITY,
                available_margin=STARTING_EQUITY,
                daily_pnl=Decimal("0"),
                kill_switch_active=False,
                updated_at=now,
            )
            self.session.add(account)
            await self.session.flush()
        elif refresh:
            account.updated_at = now
            await self.session.flush()
        return account

    async def _locked_run(self, run_id: UUID) -> AnalysisRun:
        run = await self.session.get(AnalysisRun, run_id, with_for_update=True)
        if run is None or run.status != "AWAITING_APPROVAL":
            raise ValueError("proposal is no longer awaiting approval")
        return run


def _intent(row: OrderIntentRecord) -> OrderIntent:
    return OrderIntent(
        intent_id=row.id,
        revision=row.revision,
        created_at=row.created_at,
        symbol=row.symbol,
        side=Side(row.side),
        notional=row.notional,
        order_type=OrderType(row.order_type),
        limit_price=row.limit_price,
        leverage=row.leverage,
        stop_loss=row.stop_loss,
        take_profit=row.take_profit,
        reduce_only=row.reduce_only,
        time_in_force=TimeInForce(row.time_in_force),
        thesis=row.thesis,
        invalidation_condition=row.invalidation_condition,
    )


def _intent_record(run_id: UUID, intent: OrderIntent) -> OrderIntentRecord:
    return OrderIntentRecord(
        id=intent.intent_id,
        run_id=run_id,
        revision=intent.revision,
        symbol=intent.symbol,
        side=intent.side.value,
        notional=intent.notional,
        order_type=intent.order_type.value,
        limit_price=intent.limit_price,
        leverage=intent.leverage,
        stop_loss=intent.stop_loss,
        take_profit=intent.take_profit,
        reduce_only=intent.reduce_only,
        time_in_force=intent.time_in_force.value,
        thesis=intent.thesis,
        invalidation_condition=intent.invalidation_condition,
    )


def _audit(actor_id: str, action: str, run_id: UUID, payload: dict[str, Any]) -> AuditEvent:
    return AuditEvent(
        actor_id=actor_id,
        action=action,
        resource_type="analysis_run",
        resource_id=str(run_id),
        payload=payload,
    )
