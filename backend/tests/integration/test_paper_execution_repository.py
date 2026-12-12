import os
from datetime import UTC, datetime
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import delete, select

from perpatrader.application.execution import (
    ApprovalAction,
    ApprovalCommand,
    ExecutionCandidate,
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
)
from perpatrader.infrastructure.db.session import Database

pytestmark = [pytest.mark.asyncio, pytest.mark.integration]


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


def _intent() -> OrderIntent:
    return OrderIntent(
        intent_id=uuid4(),
        revision=1,
        created_at=datetime.now(UTC),
        symbol="TSTEXE",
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
