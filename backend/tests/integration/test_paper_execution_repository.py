import os
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from perpatrader.application.execution import (
    ApprovalAction,
    ApprovalCommand,
    ApprovalExecutionService,
    ExecutionCandidate,
    ReducePositionCommand,
)
from perpatrader.domain.orders import OrderIntent, OrderState, OrderType, Side, TimeInForce
from perpatrader.domain.risk import GateDecision
from perpatrader.infrastructure.db.execution_repository import SqlAlchemyExecutionStore
from perpatrader.infrastructure.db.models import (
    AnalysisRun,
    AuditEvent,
    FillRecord,
    OrderIntentRecord,
    OrderRecord,
    OrderTransitionRecord,
    PaperAccountRecord,
    PaperPositionRecord,
    PerpMarketSnapshot,
)
from perpatrader.infrastructure.db.session import Database

pytestmark = [pytest.mark.asyncio, pytest.mark.integration]


async def test_approval_candidate_uses_latest_market_mark() -> None:
    database_url = os.getenv("TEST_DATABASE_URL")
    if database_url is None:
        pytest.skip("TEST_DATABASE_URL is not configured")

    actor_id = f"latest-mark-{uuid4()}"
    run_id = uuid4()
    intent = _intent(symbol="TSTMARK")
    now = datetime.now(UTC)
    database = Database(database_url)
    try:
        async with database.session_factory() as session:
            session.add_all(
                [
                    AnalysisRun(
                        id=run_id,
                        symbol=intent.symbol,
                        as_of=now - timedelta(minutes=2),
                        execution_network="PAPER",
                        analysis_network="MAINNET",
                        status="AWAITING_APPROVAL",
                        analysis_outcome="LONG",
                        proposal_disposition="PROPOSED",
                        trader_brief={},
                        config_versions={},
                        created_by=actor_id,
                    ),
                    OrderIntentRecord(
                        id=intent.intent_id,
                        run_id=run_id,
                        revision=1,
                        symbol=intent.symbol,
                        side=intent.side.value,
                        notional=intent.notional,
                        order_type=intent.order_type.value,
                        limit_price=intent.limit_price,
                        leverage=intent.leverage,
                        stop_loss=intent.stop_loss,
                        take_profit=intent.take_profit,
                        reduce_only=False,
                        time_in_force=intent.time_in_force.value,
                        thesis=intent.thesis,
                        invalidation_condition=intent.invalidation_condition,
                    ),
                    _market_snapshot(
                        source_id=f"test:approval-old:{run_id}",
                        symbol=intent.symbol,
                        available_at=now - timedelta(minutes=2),
                        mark=Decimal("50000"),
                    ),
                    _market_snapshot(
                        source_id=f"test:approval-latest:{run_id}",
                        symbol=intent.symbol,
                        available_at=now,
                        mark=Decimal("50300"),
                    ),
                ]
            )
            await session.commit()

            store = SqlAlchemyExecutionStore(session, model_profile="demo")
            candidate = await store.load_candidate(run_id, actor_id)

            assert candidate is not None
            assert candidate.mark_price == Decimal("50300")
            assert candidate.market_available_at == now
            result = await ApprovalExecutionService(store).decide(
                run_id,
                ApprovalCommand(action=ApprovalAction.APPROVE),
                actor_id=actor_id,
            )
            assert result is not None and result.gate is not None
            assert result.status == "GATE_REJECTED"
            price_check = next(
                check for check in result.gate.checks if check.code.value == "PRICE_BAND"
            )
            assert price_check.passed is False
    finally:
        async with database.session_factory() as cleanup:
            await cleanup.execute(delete(AuditEvent).where(AuditEvent.actor_id == actor_id))
            await cleanup.execute(
                delete(PaperAccountRecord).where(PaperAccountRecord.actor_id == actor_id)
            )
            await cleanup.execute(
                delete(PerpMarketSnapshot).where(
                    PerpMarketSnapshot.source_id.in_(
                        [f"test:approval-old:{run_id}", f"test:approval-latest:{run_id}"]
                    )
                )
            )
            await cleanup.execute(delete(AnalysisRun).where(AnalysisRun.id == run_id))
            await cleanup.commit()
        await database.dispose()


async def test_paper_fill_persists_lifecycle_partial_fills_and_protective_stop() -> None:
    database_url = os.getenv("TEST_DATABASE_URL")
    if database_url is None:
        pytest.skip("TEST_DATABASE_URL is not configured")

    actor_id = f"paper-lifecycle-{uuid4()}"
    run_id = uuid4()
    intent = _intent()
    now = datetime.now(UTC)
    database = Database(database_url)
    try:
        async with database.session_factory() as session:
            session.add_all(
                [
                    AnalysisRun(
                        id=run_id,
                        symbol=intent.symbol,
                        as_of=now,
                        execution_network="PAPER",
                        analysis_network="MAINNET",
                        status="AWAITING_APPROVAL",
                        analysis_outcome="LONG",
                        proposal_disposition="PROPOSED",
                        trader_brief={},
                        config_versions={},
                        created_by=actor_id,
                    ),
                    OrderIntentRecord(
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
                    ),
                ]
            )
            await session.commit()

            store = SqlAlchemyExecutionStore(session, model_profile="demo")
            result = await store.execute(
                run_id,
                ExecutionCandidate(
                    intent=intent,
                    mark_price=intent.limit_price,
                    market_available_at=now,
                    daily_pnl=Decimal("0"),
                    current_position_notional=Decimal("0"),
                    total_exposure=Decimal("0"),
                    account_available_at=now,
                    kill_switch_active=False,
                ),
                intent,
                ApprovalCommand(action=ApprovalAction.APPROVE),
                GateDecision(limits_version="test", passed=True, checks=()),
                actor_id,
            )

            orders = (
                await session.scalars(
                    select(OrderRecord)
                    .where(OrderRecord.run_id == run_id)
                    .order_by(OrderRecord.purpose)
                )
            ).all()
            entry = next(order for order in orders if order.purpose == "ENTRY")
            stop = next(order for order in orders if order.purpose == "STOP")
            transitions = (
                await session.scalars(
                    select(OrderTransitionRecord)
                    .where(OrderTransitionRecord.order_id == entry.id)
                    .order_by(OrderTransitionRecord.id)
                )
            ).all()
            fills = (
                await session.scalars(
                    select(FillRecord)
                    .where(FillRecord.order_id == entry.id)
                    .order_by(FillRecord.filled_at)
                )
            ).all()
            desk = await store.desk(actor_id, model_profile="demo")

            assert result.status == "FILLED"
            assert entry.state == OrderState.FILLED.value
            assert [transition.to_state for transition in transitions] == [
                OrderState.INTENT.value,
                OrderState.CHECKED.value,
                OrderState.SUBMITTED.value,
                OrderState.ACKNOWLEDGED.value,
                OrderState.PARTIALLY_FILLED.value,
                OrderState.FILLED.value,
            ]
            assert len(fills) == 2
            assert sum((fill.quantity for fill in fills), start=Decimal("0")) == Decimal(
                entry.requested_quantity
            )
            assert stop.state == OrderState.ACKNOWLEDGED.value
            assert stop.trigger_price == intent.stop_loss
            assert len(desk.open_orders) == 1
            assert desk.open_orders[0].purpose == "STOP"
            assert desk.open_orders[0].reduce_only is True

            reduction = await ApprovalExecutionService(store).reduce_position(
                intent.symbol,
                ReducePositionCommand(fraction=Decimal("0.5")),
                actor_id=actor_id,
            )
            assert reduction is not None
            assert reduction.status == "FILLED"
            requested_half = entry.requested_quantity / Decimal("2")
            assert Decimal("0") < requested_half - reduction.closed_quantity <= PAPER_LOT_SIZE
            assert (
                reduction.remaining_quantity == entry.requested_quantity - reduction.closed_quantity
            )
            reduced_position = await session.scalar(
                select(PaperPositionRecord).where(
                    PaperPositionRecord.actor_id == actor_id,
                    PaperPositionRecord.symbol == intent.symbol,
                )
            )
            assert reduced_position is not None
            assert reduced_position.quantity == reduction.remaining_quantity
            resized_stop = await session.get(OrderRecord, stop.id)
            assert resized_stop is not None
            assert resized_stop.requested_quantity == reduction.remaining_quantity
            reconciliation = await store.reconcile(actor_id)
            assert reconciliation.healthy is True
            assert reconciliation.differences == ()

            full_close = await ApprovalExecutionService(store).reduce_position(
                intent.symbol,
                ReducePositionCommand(fraction=Decimal("1")),
                actor_id=actor_id,
            )
            assert full_close is not None
            assert full_close.status == "FILLED"
            assert full_close.remaining_quantity == Decimal("0")
            assert (
                await session.scalar(
                    select(PaperPositionRecord).where(
                        PaperPositionRecord.actor_id == actor_id,
                        PaperPositionRecord.symbol == intent.symbol,
                    )
                )
                is None
            )
            closed_stop = await session.get(OrderRecord, stop.id)
            assert closed_stop is not None
            assert closed_stop.state == OrderState.CANCELLED.value
            final_reconciliation = await store.reconcile(actor_id)
            assert final_reconciliation.healthy is True
            assert final_reconciliation.checked_positions == 0
            assert final_reconciliation.checked_open_orders == 0
    finally:
        async with database.session_factory() as cleanup:
            await cleanup.execute(delete(AuditEvent).where(AuditEvent.actor_id == actor_id))
            await cleanup.execute(
                delete(PaperPositionRecord).where(PaperPositionRecord.actor_id == actor_id)
            )
            await cleanup.execute(
                delete(PaperAccountRecord).where(PaperAccountRecord.actor_id == actor_id)
            )
            await cleanup.execute(delete(AnalysisRun).where(AnalysisRun.id == run_id))
            await cleanup.commit()
        await database.dispose()


async def test_paper_protective_stop_triggers_from_latest_mark() -> None:
    database_url = os.getenv("TEST_DATABASE_URL")
    if database_url is None:
        pytest.skip("TEST_DATABASE_URL is not configured")

    actor_id = f"paper-stop-{uuid4()}"
    run_id = uuid4()
    source_id = f"test:paper-stop:{uuid4()}"
    intent = _intent(symbol="TSTSTOP")
    now = datetime.now(UTC)
    database = Database(database_url)
    try:
        async with database.session_factory() as session:
            session.add_all(
                [
                    AnalysisRun(
                        id=run_id,
                        symbol=intent.symbol,
                        as_of=now,
                        execution_network="PAPER",
                        analysis_network="MAINNET",
                        status="AWAITING_APPROVAL",
                        analysis_outcome="LONG",
                        proposal_disposition="PROPOSED",
                        trader_brief={},
                        config_versions={},
                        created_by=actor_id,
                    ),
                    OrderIntentRecord(
                        id=intent.intent_id,
                        run_id=run_id,
                        revision=1,
                        symbol=intent.symbol,
                        side=intent.side.value,
                        notional=intent.notional,
                        order_type=intent.order_type.value,
                        limit_price=intent.limit_price,
                        leverage=intent.leverage,
                        stop_loss=intent.stop_loss,
                        take_profit=intent.take_profit,
                        reduce_only=False,
                        time_in_force=intent.time_in_force.value,
                        thesis=intent.thesis,
                        invalidation_condition=intent.invalidation_condition,
                    ),
                ]
            )
            await session.commit()
            store = SqlAlchemyExecutionStore(session, model_profile="demo")
            await store.execute(
                run_id,
                ExecutionCandidate(
                    intent=intent,
                    mark_price=intent.limit_price,
                    market_available_at=now,
                    daily_pnl=Decimal("0"),
                    current_position_notional=Decimal("0"),
                    total_exposure=Decimal("0"),
                    account_available_at=now,
                    kill_switch_active=False,
                ),
                intent,
                ApprovalCommand(action=ApprovalAction.APPROVE),
                GateDecision(limits_version="test", passed=True, checks=()),
                actor_id,
            )
            session.add(
                PerpMarketSnapshot(
                    source_id=source_id,
                    source="TEST",
                    network="MAINNET",
                    symbol=intent.symbol,
                    observed_at=now,
                    available_at=now,
                    ingested_at=now,
                    mark_price=Decimal("48000"),
                    oracle_price=Decimal("48000"),
                    mid_price=Decimal("48000"),
                    funding_rate=Decimal("0"),
                    open_interest=Decimal("100"),
                    day_notional_volume=Decimal("1000000"),
                )
            )
            await session.commit()

            desk = await store.desk(actor_id, model_profile="demo")
            stop = await session.scalar(
                select(OrderRecord).where(
                    OrderRecord.actor_id == actor_id,
                    OrderRecord.purpose == "STOP",
                )
            )
            assert desk.positions == ()
            assert desk.open_orders == ()
            assert stop is not None
            assert stop.state == OrderState.FILLED.value
            assert stop.average_fill_price == Decimal("48000")
            assert (
                await session.scalar(select(FillRecord).where(FillRecord.order_id == stop.id))
                is not None
            )
    finally:
        async with database.session_factory() as cleanup:
            await cleanup.execute(delete(AuditEvent).where(AuditEvent.actor_id == actor_id))
            await cleanup.execute(
                delete(PaperPositionRecord).where(PaperPositionRecord.actor_id == actor_id)
            )
            await cleanup.execute(
                delete(PaperAccountRecord).where(PaperAccountRecord.actor_id == actor_id)
            )
            await cleanup.execute(delete(AnalysisRun).where(AnalysisRun.id == run_id))
            await cleanup.execute(
                delete(PerpMarketSnapshot).where(PerpMarketSnapshot.source_id == source_id)
            )
            await cleanup.commit()
        await database.dispose()


async def test_kill_switch_can_explicitly_flatten_protected_positions() -> None:
    database_url = os.getenv("TEST_DATABASE_URL")
    if database_url is None:
        pytest.skip("TEST_DATABASE_URL is not configured")

    actor_id = f"paper-kill-{uuid4()}"
    run_id = uuid4()
    intent = _intent(symbol="TSTKILL")
    now = datetime.now(UTC)
    database = Database(database_url)
    try:
        async with database.session_factory() as session:
            store = SqlAlchemyExecutionStore(session, model_profile="demo")
            await _seed_position(session, store, actor_id, run_id, intent, now)

            desk = await store.set_kill_switch(actor_id, active=True, flatten_positions=True)
            stop = await session.scalar(
                select(OrderRecord).where(
                    OrderRecord.actor_id == actor_id,
                    OrderRecord.purpose == "STOP",
                )
            )
            assert desk.account.kill_switch_active is True
            assert desk.positions == ()
            assert desk.open_orders == ()
            assert stop is not None
            assert stop.state == OrderState.FILLED.value
            transition = await session.scalar(
                select(OrderTransitionRecord)
                .where(OrderTransitionRecord.order_id == stop.id)
                .order_by(OrderTransitionRecord.id.desc())
                .limit(1)
            )
            assert transition is not None
            assert transition.reason == "kill_switch_flatten"
    finally:
        async with database.session_factory() as cleanup:
            await cleanup.execute(delete(AuditEvent).where(AuditEvent.actor_id == actor_id))
            await cleanup.execute(
                delete(PaperPositionRecord).where(PaperPositionRecord.actor_id == actor_id)
            )
            await cleanup.execute(
                delete(PaperAccountRecord).where(PaperAccountRecord.actor_id == actor_id)
            )
            await cleanup.execute(delete(AnalysisRun).where(AnalysisRun.id == run_id))
            await cleanup.commit()
        await database.dispose()


async def _seed_position(
    session: AsyncSession,
    store: SqlAlchemyExecutionStore,
    actor_id: str,
    run_id: UUID,
    intent: OrderIntent,
    now: datetime,
) -> None:
    session.add_all(
        [
            AnalysisRun(
                id=run_id,
                symbol=intent.symbol,
                as_of=now,
                execution_network="PAPER",
                analysis_network="MAINNET",
                status="AWAITING_APPROVAL",
                analysis_outcome="LONG",
                proposal_disposition="PROPOSED",
                trader_brief={},
                config_versions={},
                created_by=actor_id,
            ),
            OrderIntentRecord(
                id=intent.intent_id,
                run_id=run_id,
                revision=1,
                symbol=intent.symbol,
                side=intent.side.value,
                notional=intent.notional,
                order_type=intent.order_type.value,
                limit_price=intent.limit_price,
                leverage=intent.leverage,
                stop_loss=intent.stop_loss,
                take_profit=intent.take_profit,
                reduce_only=False,
                time_in_force=intent.time_in_force.value,
                thesis=intent.thesis,
                invalidation_condition=intent.invalidation_condition,
            ),
        ]
    )
    await session.commit()
    await store.execute(
        run_id,
        ExecutionCandidate(
            intent=intent,
            mark_price=intent.limit_price,
            market_available_at=now,
            daily_pnl=Decimal("0"),
            current_position_notional=Decimal("0"),
            total_exposure=Decimal("0"),
            account_available_at=now,
            kill_switch_active=False,
        ),
        intent,
        ApprovalCommand(action=ApprovalAction.APPROVE),
        GateDecision(limits_version="test", passed=True, checks=()),
        actor_id,
    )


def _intent(*, symbol: str = "TSTEXE") -> OrderIntent:
    return OrderIntent(
        intent_id=uuid4(),
        revision=1,
        created_at=datetime.now(UTC),
        symbol=symbol,
        side=Side.BUY,
        notional=Decimal("1000"),
        order_type=OrderType.LIMIT,
        limit_price=Decimal("50000.07"),
        leverage=2,
        stop_loss=Decimal("49000"),
        take_profit=Decimal("52000"),
        reduce_only=False,
        time_in_force=TimeInForce.GTC,
        thesis="Integration fixture",
        invalidation_condition="Protective stop",
    )


def _market_snapshot(
    *, source_id: str, symbol: str, available_at: datetime, mark: Decimal
) -> PerpMarketSnapshot:
    return PerpMarketSnapshot(
        source_id=source_id,
        source="HYPERLIQUID",
        network="MAINNET",
        symbol=symbol,
        observed_at=available_at,
        available_at=available_at,
        ingested_at=available_at,
        mark_price=mark,
        oracle_price=mark,
        mid_price=mark,
        funding_rate=Decimal("0.00001"),
        open_interest=Decimal("25000"),
        day_notional_volume=Decimal("123456789"),
    )


PAPER_LOT_SIZE = Decimal("0.00001")
