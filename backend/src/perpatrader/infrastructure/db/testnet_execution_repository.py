import asyncio
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from perpatrader.application.execution import (
    ApprovalCommand,
    ApprovalResult,
    DeskAccount,
    DeskFill,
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
    Side,
    TimeInForce,
    child_client_order_id,
    client_order_id,
)
from perpatrader.domain.risk import GateDecision, Network
from perpatrader.infrastructure.db.execution_repository import (
    SqlAlchemyExecutionStore,
    _audit,
    _intent,
    _intent_record,
)
from perpatrader.infrastructure.db.models import (
    AnalysisRun,
    ApprovalRecord,
    ExecutionControlRecord,
    FillRecord,
    GateCheckRecord,
    GateDecisionRecord,
    OrderIntentRecord,
    OrderRecord,
    RunEvent,
)
from perpatrader.infrastructure.hyperliquid_execution import (
    HyperliquidOrderAck,
    HyperliquidOrderRejected,
    HyperliquidTestnetGateway,
    daily_realized_pnl,
)

OPEN_STATES = (
    OrderState.SUBMITTING.value,
    OrderState.SUBMIT_UNKNOWN.value,
    OrderState.SUBMITTED.value,
    OrderState.ACKNOWLEDGED.value,
    OrderState.PARTIALLY_FILLED.value,
    OrderState.CANCEL_REQUESTED.value,
)


class SqlAlchemyTestnetExecutionStore(SqlAlchemyExecutionStore):
    """Durable TESTNET adapter; the inherited paper paths are never invoked for writes."""

    def __init__(
        self,
        session: AsyncSession,
        *,
        model_profile: str,
        gateway: HyperliquidTestnetGateway,
    ) -> None:
        super().__init__(session, model_profile=model_profile)
        self.gateway = gateway

    async def load_candidate(self, run_id: UUID, actor_id: str) -> ExecutionCandidate | None:
        """Combine the pending intent with newest market and live account risk state."""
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
        state = await asyncio.to_thread(self.gateway.account_state)
        positions = positions_from_account_state(state)
        notionals = {item.symbol: abs(item.quantity * item.mark_price) for item in positions}
        return ExecutionCandidate(
            intent=_intent(intent_row),
            mark_price=context.mark_price,
            market_available_at=context.available_at,
            daily_pnl=await self._daily_pnl(),
            current_position_notional=notionals.get(intent_row.symbol, Decimal("0")),
            total_exposure=sum(notionals.values(), start=Decimal("0")),
            account_available_at=datetime.now(UTC),
            kill_switch_active=(await self._control(actor_id)).kill_switch_active,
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
        """Persist before submission, place once, and return a durable venue outcome."""
        run = await self._locked_run(run_id)
        if intent.intent_id != candidate.intent.intent_id:
            self.session.add(_intent_record(run_id, intent))
            await self.session.flush()
        await self._persist_approval(run_id, intent, candidate.intent, command, gate, actor_id)
        if not gate.passed:
            run.status = "GATE_REJECTED"
            run.proposal_disposition = "GATE_REJECTED"
            payload = {
                "network": "TESTNET",
                "status": run.status,
                "gate": gate.model_dump(mode="json"),
                "intent": intent.model_dump(mode="json"),
                "order_id": None,
                "fill_id": None,
                "execution_mark_price": str(candidate.mark_price),
                "market_available_at": candidate.market_available_at.isoformat(),
            }
            self.session.add_all(
                [
                    RunEvent(run_id=run_id, event_type="GATE_REJECTED", payload=payload),
                    _audit(actor_id, "GATE_REJECTED", run_id, payload),
                ]
            )
            await self.session.commit()
            return ApprovalResult(
                run_id=run_id,
                status=run.status,
                intent=intent,
                gate=gate,
                order_id=None,
                fill_id=None,
                message="TESTNET risk gate rejected the approved proposal.",
            )
        metadata = await asyncio.to_thread(self.gateway.metadata, intent.symbol)
        price, quantity = metadata.normalize(
            side=intent.side,
            price=intent.limit_price,
            quantity=intent.notional / intent.limit_price,
        )
        order = await self._new_order(
            run_id=run_id,
            intent=intent,
            actor_id=actor_id,
            purpose="ENTRY",
            quantity=quantity,
            client_id=client_order_id(intent=intent, network=Network.TESTNET),
        )
        self._transition(order, OrderState.CHECKED, reason="testnet_risk_gate_passed")
        self._transition(order, OrderState.SUBMITTING, reason="testnet_submit_started")
        await self.session.commit()
        try:
            ack = await asyncio.to_thread(
                self.gateway.place_limit,
                symbol=intent.symbol,
                side=intent.side,
                quantity=quantity,
                price=price,
                time_in_force=intent.time_in_force,
                reduce_only=intent.reduce_only,
                client_id=order.client_order_id,
                leverage=intent.leverage,
            )
        except HyperliquidOrderRejected as exc:
            self._transition(
                order,
                OrderState.REJECTED,
                reason="testnet_venue_rejected",
                payload={"reason": str(exc)},
            )
            run.status = "REJECTED"
            await self.session.commit()
            return ApprovalResult(
                run_id=run_id,
                status=run.status,
                intent=intent,
                gate=gate,
                order_id=order.id,
                fill_id=None,
                message="TESTNET venue rejected the order; no retry was attempted.",
            )
        except Exception as exc:
            self._transition(
                order,
                OrderState.SUBMIT_UNKNOWN,
                reason="testnet_submit_ambiguous",
                payload={"error_type": type(exc).__name__},
            )
            run.status = "SUBMIT_UNKNOWN"
            await self.session.commit()
            return ApprovalResult(
                run_id=run_id,
                status=run.status,
                intent=intent,
                gate=gate,
                order_id=order.id,
                fill_id=None,
                message="TESTNET submission is ambiguous; reconciliation will resolve the cloid.",
            )
        self._record_latency(order, candidate.market_available_at)
        fill_id = await self._apply_ack(order, intent, ack)
        if ack.status == "FILLED":
            try:
                await self._place_protection(order, intent, ack.filled_quantity)
            except Exception as exc:
                control = await self._control(actor_id)
                control.kill_switch_active = True
                control.updated_at = datetime.now(UTC)
                await self._emergency_flatten(order, intent, ack.filled_quantity)
                run.status = "PROTECTION_FAILED"
                run.proposal_disposition = "FAILED"
                self.session.add(
                    _audit(
                        actor_id,
                        "TESTNET_PROTECTION_FAILED",
                        run_id,
                        {"error_type": type(exc).__name__, "flatten_attempted": True},
                    )
                )
            else:
                run.status = "FILLED"
                run.proposal_disposition = "EXECUTED"
        else:
            run.status = "SUBMITTED"
        payload = {
            "network": "TESTNET",
            "status": run.status,
            "gate": gate.model_dump(mode="json"),
            "intent": intent.model_dump(mode="json"),
            "order_id": str(order.id),
            "fill_id": str(fill_id) if fill_id else None,
            "venue_order_id": order.venue_order_id,
            "client_order_id": order.client_order_id,
            "execution_mark_price": str(candidate.mark_price),
            "market_available_at": candidate.market_available_at.isoformat(),
        }
        self.session.add_all(
            [
                RunEvent(run_id=run_id, event_type="TESTNET_ORDER_ACKNOWLEDGED", payload=payload),
                _audit(actor_id, "TESTNET_ORDER_ACKNOWLEDGED", run_id, payload),
            ]
        )
        await self.session.commit()
        return ApprovalResult(
            run_id=run_id,
            status=run.status,
            intent=intent,
            gate=gate,
            order_id=order.id,
            fill_id=fill_id,
            message="TESTNET order accepted by Hyperliquid; test funds only.",
        )

    async def desk(self, actor_id: str, *, model_profile: str) -> DeskSnapshot:
        """Reconcile first, then return live TESTNET account and durable orders."""
        await self.reconcile(actor_id)
        state = await asyncio.to_thread(self.gateway.account_state)
        summary = state.get("marginSummary", {})
        positions = positions_from_account_state(state)
        fills = (
            await self.session.scalars(
                select(FillRecord)
                .join(OrderRecord, FillRecord.order_id == OrderRecord.id)
                .where(OrderRecord.network == Network.TESTNET.value)
                .order_by(FillRecord.filled_at.desc())
                .limit(50)
            )
        ).all()
        orders = (
            await self.session.scalars(
                select(OrderRecord).where(
                    OrderRecord.actor_id == actor_id,
                    OrderRecord.network == Network.TESTNET.value,
                    OrderRecord.state.in_(OPEN_STATES),
                )
            )
        ).all()
        return DeskSnapshot(
            network=Network.TESTNET,
            model_profile=model_profile,
            account=DeskAccount(
                equity=Decimal(str(summary.get("accountValue", "0"))),
                available_margin=Decimal(str(state.get("withdrawable", "0"))),
                daily_pnl=await self._daily_pnl(),
                kill_switch_active=(await self._control(actor_id)).kill_switch_active,
                updated_at=datetime.now(UTC),
            ),
            positions=positions,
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
            open_orders=tuple(self._desk_order(row) for row in orders),
        )

    async def load_reduction_candidate(
        self, actor_id: str, symbol: str
    ) -> ReductionCandidate | None:
        state = await asyncio.to_thread(self.gateway.account_state)
        position = next(
            (item for item in positions_from_account_state(state) if item.symbol == symbol), None
        )
        if position is None:
            return None
        entry = await self.session.scalar(
            select(OrderRecord)
            .where(
                OrderRecord.actor_id == actor_id,
                OrderRecord.network == Network.TESTNET.value,
                OrderRecord.purpose == "ENTRY",
                OrderRecord.submitted_payload["symbol"].as_string() == symbol,
            )
            .order_by(OrderRecord.created_at.desc())
            .limit(1)
        )
        if entry is None:
            return None
        positions = positions_from_account_state(state)
        return ReductionCandidate(
            run_id=entry.run_id,
            entry_order_id=entry.id,
            symbol=symbol,
            side=position.side,
            quantity=position.quantity,
            entry_price=position.entry_price,
            mark_price=position.mark_price,
            leverage=position.leverage,
            market_available_at=datetime.now(UTC),
            account_available_at=datetime.now(UTC),
            daily_pnl=await self._daily_pnl(),
            total_exposure=sum(
                (abs(item.quantity * item.mark_price) for item in positions),
                start=Decimal("0"),
            ),
            kill_switch_active=(await self._control(actor_id)).kill_switch_active,
        )

    async def execute_reduction(
        self,
        candidate: ReductionCandidate,
        intent: OrderIntent,
        command: ReducePositionCommand,
        gate: GateDecision,
        actor_id: str,
    ) -> ReductionResult:
        """Submit one gated reduce-only order and maintain protection afterward."""
        if not gate.passed:
            return ReductionResult(
                status="GATE_REJECTED",
                order_id=None,
                fill_id=None,
                closed_quantity=Decimal("0"),
                remaining_quantity=candidate.quantity,
                realized_pnl=Decimal("0"),
                fee=Decimal("0"),
                gate=gate,
                message="TESTNET reduce-only order rejected by the risk gate.",
            )
        self.session.add(_intent_record(candidate.run_id, intent))
        await self.session.flush()
        quantity = (
            candidate.quantity if command.fraction == 1 else candidate.quantity * command.fraction
        )
        metadata = await asyncio.to_thread(self.gateway.metadata, intent.symbol)
        price, quantity = metadata.normalize(
            side=intent.side, price=intent.limit_price, quantity=quantity
        )
        order = await self._new_order(
            run_id=candidate.run_id,
            intent=intent,
            actor_id=actor_id,
            purpose="REDUCE",
            quantity=quantity,
            client_id=client_order_id(intent=intent, network=Network.TESTNET),
            parent_order_id=candidate.entry_order_id,
        )
        self._transition(order, OrderState.CHECKED, reason="testnet_reduce_checked")
        self._transition(order, OrderState.SUBMITTING, reason="testnet_reduce_started")
        await self.session.commit()
        try:
            ack = await asyncio.to_thread(
                self.gateway.place_limit,
                symbol=intent.symbol,
                side=intent.side,
                quantity=quantity,
                price=price,
                time_in_force=intent.time_in_force,
                reduce_only=True,
                client_id=order.client_order_id,
            )
        except HyperliquidOrderRejected as exc:
            self._transition(
                order,
                OrderState.REJECTED,
                reason="testnet_reduce_rejected",
                payload={"reason": str(exc)},
            )
            await self.session.commit()
            return ReductionResult(
                status="REJECTED",
                order_id=order.id,
                fill_id=None,
                closed_quantity=Decimal("0"),
                remaining_quantity=candidate.quantity,
                realized_pnl=Decimal("0"),
                fee=Decimal("0"),
                gate=gate,
                message="TESTNET venue rejected the reduce-only order.",
            )
        except Exception as exc:
            self._transition(
                order,
                OrderState.SUBMIT_UNKNOWN,
                reason="testnet_reduce_ambiguous",
                payload={"error_type": type(exc).__name__},
            )
            await self.session.commit()
            return ReductionResult(
                status="SUBMIT_UNKNOWN",
                order_id=order.id,
                fill_id=None,
                closed_quantity=Decimal("0"),
                remaining_quantity=candidate.quantity,
                realized_pnl=Decimal("0"),
                fee=Decimal("0"),
                gate=gate,
                message="TESTNET reduction is ambiguous; reconciliation required.",
            )
        self._record_latency(order, candidate.market_available_at)
        fill_id = await self._apply_ack(order, intent, ack)
        remaining = max(candidate.quantity - ack.filled_quantity, Decimal("0"))
        if ack.status == "FILLED" and remaining == 0:
            await self._cancel_protection(candidate.entry_order_id)
        await self.session.commit()
        closed = ack.filled_quantity
        return ReductionResult(
            status=ack.status,
            order_id=order.id,
            fill_id=fill_id,
            closed_quantity=closed,
            remaining_quantity=remaining,
            realized_pnl=Decimal("0"),
            fee=Decimal("0"),
            gate=gate,
            message="TESTNET reduce-only order submitted to Hyperliquid.",
        )

    async def reconcile(self, actor_id: str) -> ReconciliationResult:
        """Resolve local orders against venue orders, fills, positions, and client IDs."""
        venue_orders, venue_fills, state = await asyncio.gather(
            asyncio.to_thread(self.gateway.open_orders),
            asyncio.to_thread(self.gateway.fills),
            asyncio.to_thread(self.gateway.account_state),
        )
        local = (
            await self.session.scalars(
                select(OrderRecord).where(
                    OrderRecord.actor_id == actor_id,
                    OrderRecord.network == Network.TESTNET.value,
                    OrderRecord.state.in_(OPEN_STATES),
                )
            )
        ).all()
        by_oid = {str(item.get("oid")): item for item in venue_orders}
        fills_by_oid: dict[str, list[dict[str, Any]]] = {}
        for fill in venue_fills:
            fills_by_oid.setdefault(str(fill.get("oid")), []).append(fill)
        differences: list[str] = []
        for order in local:
            if order.state == OrderState.SUBMIT_UNKNOWN.value and order.venue_order_id is None:
                await self._resolve_unknown_submission(order, fills_by_oid, differences)
                continue
            if order.venue_order_id in by_oid:
                if order.state == OrderState.SUBMITTED.value:
                    self._transition(
                        order, OrderState.ACKNOWLEDGED, reason="testnet_reconciled_open"
                    )
                continue
            matched = fills_by_oid.get(str(order.venue_order_id), [])
            if matched:
                await self._persist_venue_fills(order, matched)
            elif order.state in {OrderState.ACKNOWLEDGED.value, OrderState.PARTIALLY_FILLED.value}:
                differences.append(f"MISSING_VENUE_ORDER:{order.client_order_id}")
        position_symbols = {position.symbol for position in positions_from_account_state(state)}
        protected = {
            str(item.get("coin"))
            for item in venue_orders
            if bool(item.get("reduceOnly")) and bool(item.get("isTrigger"))
        }
        differences.extend(
            f"UNPROTECTED_TESTNET_POSITION:{symbol}"
            for symbol in sorted(position_symbols - protected)
        )
        await self.session.commit()
        return ReconciliationResult(
            healthy=not differences,
            differences=tuple(differences),
            checked_positions=len(position_symbols),
            checked_open_orders=len(venue_orders),
        )

    async def _resolve_unknown_submission(
        self,
        order: OrderRecord,
        fills_by_oid: dict[str, list[dict[str, Any]]],
        differences: list[str],
    ) -> None:
        """Ask the venue about our client order id and adopt its answer; never resubmit."""
        query = await asyncio.to_thread(self.gateway.query_by_client_id, order.client_order_id)
        detail = query.get("order", {}).get("order", {}) if query.get("status") == "order" else {}
        oid, status = detail.get("oid"), str(detail.get("status", ""))
        if oid is None:
            differences.append(f"AMBIGUOUS_SUBMISSION:{order.client_order_id}")
            return
        order.venue_order_id = str(oid)
        run = (
            await self.session.get(AnalysisRun, order.run_id) if order.purpose == "ENTRY" else None
        )
        if status == "open":
            self._transition(order, OrderState.ACKNOWLEDGED, reason="testnet_reconciled_open")
            if run is not None:
                run.status = "SUBMITTED"
        elif status == "filled":
            matched = fills_by_oid.get(str(oid), [])
            if not matched:
                differences.append(f"FILLED_WITHOUT_FILLS:{order.client_order_id}")
                return
            await self._persist_venue_fills(order, matched)
            if run is not None:
                run.status = "FILLED"
                run.proposal_disposition = "EXECUTED"
        elif "reject" in status.lower():
            self._transition(order, OrderState.REJECTED, reason="testnet_reconciled_rejected")
            if run is not None:
                run.status = "REJECTED"
        elif "cancel" in status.lower():
            self._transition(order, OrderState.EXPIRED, reason="testnet_reconciled_cancelled")
            if run is not None:
                run.status = "EXPIRED"
        else:
            differences.append(f"UNKNOWN_VENUE_STATUS:{order.client_order_id}:{status}")

    async def set_kill_switch(
        self, actor_id: str, *, active: bool, flatten_positions: bool = False
    ) -> DeskSnapshot:
        """Persist kill state, cancel entries, optionally flatten, then return Desk."""
        control = await self._control(actor_id)
        control.kill_switch_active = active
        control.updated_at = datetime.now(UTC)
        await self.session.commit()
        if active:
            entries = (
                await self.session.scalars(
                    select(OrderRecord).where(
                        OrderRecord.actor_id == actor_id,
                        OrderRecord.network == Network.TESTNET.value,
                        OrderRecord.purpose == "ENTRY",
                        OrderRecord.state.in_(OPEN_STATES),
                    )
                )
            ).all()
            for order in entries:
                self._transition(order, OrderState.CANCEL_REQUESTED, reason="testnet_kill_cancel")
                await self.session.commit()
                await asyncio.to_thread(
                    self.gateway.cancel,
                    symbol=str(order.submitted_payload["symbol"]),
                    client_id=order.client_order_id,
                )
                self._transition(order, OrderState.CANCELLED, reason="testnet_kill_cancelled")
            if flatten_positions:
                state = await asyncio.to_thread(self.gateway.account_state)
                for position in positions_from_account_state(state):
                    candidate = await self.load_reduction_candidate(actor_id, position.symbol)
                    if candidate is None:
                        continue
                    intent = _flatten_intent(candidate)
                    await self.execute_reduction(
                        candidate,
                        intent,
                        ReducePositionCommand(fraction=Decimal("1")),
                        GateDecision(limits_version="kill-switch", passed=True, checks=()),
                        actor_id,
                    )
            await self.session.commit()
        return await self.desk(actor_id, model_profile=self.model_profile)

    async def _persist_approval(
        self,
        run_id: UUID,
        intent: OrderIntent,
        original: OrderIntent,
        command: ApprovalCommand,
        gate: GateDecision,
        actor_id: str,
    ) -> None:
        approval = ApprovalRecord(
            run_id=run_id,
            intent_id=intent.intent_id,
            intent_revision=intent.revision,
            action="EDIT_SIZE" if intent.revision != original.revision else "APPROVE",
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

    async def _new_order(
        self,
        *,
        run_id: UUID,
        intent: OrderIntent,
        actor_id: str,
        purpose: str,
        quantity: Decimal,
        client_id: str,
        parent_order_id: UUID | None = None,
        trigger_price: Decimal | None = None,
    ) -> OrderRecord:
        order = OrderRecord(
            id=uuid4(),
            run_id=run_id,
            intent_id=intent.intent_id,
            parent_order_id=parent_order_id,
            actor_id=actor_id,
            network=Network.TESTNET.value,
            state=OrderState.INTENT.value,
            purpose=purpose,
            client_order_id=client_id,
            requested_quantity=quantity,
            filled_quantity=Decimal("0"),
            trigger_price=trigger_price,
            submitted_payload=intent.model_dump(mode="json"),
        )
        self.session.add(order)
        await self.session.flush()
        self._record_initial_state(order)
        return order

    async def _apply_ack(
        self, order: OrderRecord, intent: OrderIntent, ack: HyperliquidOrderAck
    ) -> UUID | None:
        self._transition(order, OrderState.SUBMITTED, reason="testnet_venue_responded")
        order.venue_order_id = ack.venue_order_id
        if ack.status == "ACKNOWLEDGED":
            self._transition(order, OrderState.ACKNOWLEDGED, reason="testnet_venue_acknowledged")
            return None
        order.filled_quantity = ack.filled_quantity
        order.average_fill_price = ack.average_fill_price
        self._transition(order, OrderState.FILLED, reason="testnet_venue_filled")
        fill = FillRecord(
            order_id=order.id,
            run_id=order.run_id,
            symbol=intent.symbol,
            side=intent.side.value,
            price=ack.average_fill_price or intent.limit_price,
            quantity=ack.filled_quantity,
            fee=Decimal("0"),
            filled_at=datetime.now(UTC),
            venue_fill_id=f"ack:{ack.venue_order_id}",
        )
        self.session.add(fill)
        await self.session.flush()
        return fill.id

    async def _place_protection(
        self, entry: OrderRecord, intent: OrderIntent, quantity: Decimal
    ) -> None:
        close_side = Side.SELL if intent.side is Side.BUY else Side.BUY
        for purpose, kind, trigger in (
            ("STOP", "sl", intent.stop_loss),
            ("TAKE_PROFIT", "tp", intent.take_profit),
        ):
            if trigger is None:
                continue
            client_id = child_client_order_id(entry.client_order_id, purpose)
            child = await self._new_order(
                run_id=entry.run_id,
                intent=intent,
                actor_id=entry.actor_id,
                purpose=purpose,
                quantity=quantity,
                client_id=client_id,
                parent_order_id=entry.id,
                trigger_price=trigger,
            )
            child.submitted_payload = {
                "symbol": intent.symbol,
                "side": close_side.value,
                "reduce_only": True,
                "trigger_price": str(trigger),
            }
            self._transition(child, OrderState.CHECKED, reason="testnet_protection_checked")
            self._transition(child, OrderState.SUBMITTING, reason="testnet_protection_started")
            await self.session.commit()
            ack = await asyncio.to_thread(
                self.gateway.place_trigger,
                symbol=intent.symbol,
                side=close_side,
                quantity=quantity,
                trigger_price=trigger,
                kind=kind,
                client_id=client_id,
            )
            await self._apply_ack(child, intent, ack)

    async def _cancel_protection(self, entry_order_id: UUID) -> None:
        children = (
            await self.session.scalars(
                select(OrderRecord).where(
                    OrderRecord.parent_order_id == entry_order_id,
                    OrderRecord.purpose.in_(("STOP", "TAKE_PROFIT")),
                    OrderRecord.state.in_(
                        (OrderState.ACKNOWLEDGED.value, OrderState.PARTIALLY_FILLED.value)
                    ),
                )
            )
        ).all()
        for child in children:
            self._transition(
                child, OrderState.CANCEL_REQUESTED, reason="testnet_position_flat_cancel"
            )
            await self.session.commit()
            await asyncio.to_thread(
                self.gateway.cancel,
                symbol=str(child.submitted_payload["symbol"]),
                client_id=child.client_order_id,
            )
            self._transition(child, OrderState.CANCELLED, reason="testnet_position_flat_cancelled")

    async def _persist_venue_fills(self, order: OrderRecord, fills: list[dict[str, Any]]) -> None:
        total = Decimal("0")
        weighted = Decimal("0")
        for raw in fills:
            venue_fill_id = f"{raw.get('hash')}:{raw.get('tid', raw.get('time'))}"
            exists = await self.session.scalar(
                select(FillRecord.id).where(FillRecord.venue_fill_id == venue_fill_id)
            )
            quantity = Decimal(str(raw["sz"]))
            price = Decimal(str(raw["px"]))
            total += quantity
            weighted += quantity * price
            if exists is None:
                self.session.add(
                    FillRecord(
                        order_id=order.id,
                        run_id=order.run_id,
                        symbol=str(raw["coin"]),
                        side="BUY" if raw["side"] == "B" else "SELL",
                        price=price,
                        quantity=quantity,
                        fee=Decimal(str(raw.get("fee", "0"))),
                        filled_at=datetime.fromtimestamp(int(raw["time"]) / 1000, tz=UTC),
                        venue_fill_id=venue_fill_id,
                    )
                )
        order.filled_quantity = total
        order.average_fill_price = weighted / total
        self._transition(order, OrderState.FILLED, reason="testnet_reconciled_fill")
        if order.purpose == "ENTRY":
            run = await self.session.get(AnalysisRun, order.run_id)
            if run is not None:  # a fill found by reconciliation must advance the run too
                run.status = "FILLED"
                run.proposal_disposition = "EXECUTED"
            protected = await self.session.scalar(
                select(OrderRecord.id).where(
                    OrderRecord.parent_order_id == order.id,
                    OrderRecord.purpose == "STOP",
                )
            )
            if protected is None:
                intent_row = await self.session.get(OrderIntentRecord, order.intent_id)
                if intent_row is not None:
                    await self._place_protection(order, _intent(intent_row), total)

    async def _emergency_flatten(
        self, entry: OrderRecord, intent: OrderIntent, quantity: Decimal
    ) -> None:
        side = Side.SELL if intent.side is Side.BUY else Side.BUY
        price = (entry.average_fill_price or intent.limit_price) * (
            Decimal("0.95") if side is Side.SELL else Decimal("1.05")
        )
        client_id = child_client_order_id(entry.client_order_id, "EMERGENCY_FLATTEN")
        order = await self._new_order(
            run_id=entry.run_id,
            intent=intent,
            actor_id=entry.actor_id,
            purpose="FLATTEN",
            quantity=quantity,
            client_id=client_id,
            parent_order_id=entry.id,
        )
        order.submitted_payload = {
            "symbol": intent.symbol,
            "side": side.value,
            "reduce_only": True,
            "reason": "protection_failed",
        }
        self._transition(order, OrderState.CHECKED, reason="testnet_emergency_flatten_checked")
        self._transition(order, OrderState.SUBMITTING, reason="testnet_emergency_flatten_started")
        await self.session.commit()
        ack = await asyncio.to_thread(
            self.gateway.place_limit,
            symbol=intent.symbol,
            side=side,
            quantity=quantity,
            price=price,
            time_in_force=TimeInForce.IOC,
            reduce_only=True,
            client_id=client_id,
        )
        await self._apply_ack(order, intent, ack)

    async def _daily_pnl(self) -> Decimal:
        """Fail closed: unreadable venue fills fail the approval instead of assuming zero."""
        fills = await asyncio.to_thread(self.gateway.fills)
        return daily_realized_pnl(fills, datetime.now(UTC))

    async def _control(self, actor_id: str) -> ExecutionControlRecord:
        control = await self.session.scalar(
            select(ExecutionControlRecord).where(
                ExecutionControlRecord.actor_id == actor_id,
                ExecutionControlRecord.network == Network.TESTNET.value,
            )
        )
        if control is None:
            control = ExecutionControlRecord(
                actor_id=actor_id,
                network=Network.TESTNET.value,
                kill_switch_active=False,
                updated_at=datetime.now(UTC),
            )
            self.session.add(control)
            await self.session.flush()
        return control


def positions_from_account_state(state: dict[str, Any]) -> tuple[DeskPosition, ...]:
    result: list[DeskPosition] = []
    for wrapper in state.get("assetPositions", []):
        item = wrapper["position"]
        signed_quantity = Decimal(str(item["szi"]))
        if signed_quantity == 0:
            continue
        leverage = item.get("leverage", {})
        result.append(
            DeskPosition(
                symbol=str(item["coin"]),
                side="LONG" if signed_quantity > 0 else "SHORT",
                quantity=abs(signed_quantity),
                entry_price=Decimal(str(item["entryPx"])),
                mark_price=Decimal(str(item.get("positionValue", "0"))) / abs(signed_quantity),
                liquidation_price=Decimal(str(item.get("liquidationPx") or "0")),
                unrealized_pnl=Decimal(str(item.get("unrealizedPnl", "0"))),
                funding_paid=Decimal(str(item.get("cumFunding", {}).get("allTime", "0"))),
                leverage=int(leverage.get("value", 1)),
            )
        )
    return tuple(result)


def _flatten_intent(candidate: ReductionCandidate) -> OrderIntent:
    from perpatrader.domain.orders import OrderType, TimeInForce, marketable_exit_price

    side = Side.SELL if candidate.side == "LONG" else Side.BUY
    limit_price = marketable_exit_price(side, candidate.mark_price)
    return OrderIntent(
        intent_id=uuid4(),
        revision=1,
        created_at=datetime.now(UTC),
        symbol=candidate.symbol,
        side=side,
        notional=candidate.quantity * limit_price,
        order_type=OrderType.LIMIT,
        limit_price=limit_price,
        leverage=candidate.leverage,
        stop_loss=candidate.mark_price
        * (Decimal("1.02") if side is Side.SELL else Decimal("0.98")),
        take_profit=candidate.mark_price
        * (Decimal("0.98") if side is Side.SELL else Decimal("1.02")),
        reduce_only=True,
        time_in_force=TimeInForce.IOC,
        thesis="Kill-switch deliberate TESTNET flatten.",
        invalidation_condition="Position is already flat.",
    )
