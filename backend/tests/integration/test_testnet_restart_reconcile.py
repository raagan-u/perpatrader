import os
import time
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import delete, select

from perpatrader.application.execution import ApprovalAction, ApprovalCommand, ExecutionCandidate
from perpatrader.domain.orders import OrderIntent, OrderState, OrderType, Side, TimeInForce
from perpatrader.domain.risk import GateDecision
from perpatrader.infrastructure.db import Database
from perpatrader.infrastructure.db.models import (
    AnalysisRun,
    AuditEvent,
    FillRecord,
    OrderIntentRecord,
    OrderRecord,
)
from perpatrader.infrastructure.db.testnet_execution_repository import (
    SqlAlchemyTestnetExecutionStore,
)
from perpatrader.infrastructure.hyperliquid_execution import (
    HyperliquidOrderAck,
    HyperliquidSymbolMetadata,
)

pytestmark = pytest.mark.asyncio


class CrashingGateway:
    """First process: the venue accepted the order but the response never came back."""

    def metadata(self, symbol: str) -> HyperliquidSymbolMetadata:
        return HyperliquidSymbolMetadata(symbol=symbol, size_decimals=5, max_leverage=40)

    def place_limit(self, **kwargs: Any) -> HyperliquidOrderAck:
        raise TimeoutError("process died waiting for the venue acknowledgement")


class RestartedGateway:
    """Second process: reads venue truth, where the order exists under our client order id."""

    def __init__(self, *, order_status: str, fills: list[dict[str, Any]] | None = None) -> None:
        self.order_status = order_status
        self.venue_fills = fills or []
        self.triggers: list[str] = []
        self.client_id: str | None = None

    def metadata(self, symbol: str) -> HyperliquidSymbolMetadata:
        return HyperliquidSymbolMetadata(symbol=symbol, size_decimals=5, max_leverage=40)

    def open_orders(self) -> list[dict[str, Any]]:
        if self.order_status != "open":
            return []
        return [{"oid": 9001, "coin": "BTC", "reduceOnly": False, "isTrigger": False}]

    def fills(self) -> list[dict[str, Any]]:
        return self.venue_fills

    def account_state(self) -> dict[str, Any]:
        return {
            "marginSummary": {"accountValue": "1000"},
            "withdrawable": "900",
            "assetPositions": [],
        }

    def query_by_client_id(self, client_id: str) -> dict[str, Any]:
        self.client_id = client_id
        return {
            "status": "order",
            "order": {"order": {"oid": 9001, "coin": "BTC", "status": self.order_status}},
        }

    def place_trigger(self, **kwargs: Any) -> HyperliquidOrderAck:
        self.triggers.append(str(kwargs["kind"]))
        return HyperliquidOrderAck(
            venue_order_id=f"trigger-{kwargs['kind']}",
            status="ACKNOWLEDGED",
            filled_quantity=Decimal("0"),
            average_fill_price=None,
            raw={},
        )


def _intent() -> OrderIntent:
    return OrderIntent(
        intent_id=uuid4(),
        revision=1,
        created_at=datetime.now(UTC),
        symbol="BTC",
        side=Side.BUY,
        notional=Decimal("1000"),
        order_type=OrderType.LIMIT,
        limit_price=Decimal("50000"),
        leverage=2,
        stop_loss=Decimal("49000"),
        take_profit=Decimal("52000"),
        reduce_only=False,
        time_in_force=TimeInForce.GTC,
        thesis="restart reconcile fixture",
        invalidation_condition="stop",
    )


async def _crash_mid_order(database: Database, actor_id: str, run_id: UUID) -> UUID:
    intent = _intent()
    now = datetime.now(UTC)
    async with database.session_factory() as session:
        session.add_all(
            [
                AnalysisRun(
                    id=run_id,
                    symbol="BTC",
                    as_of=now,
                    execution_network="TESTNET",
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
                    symbol="BTC",
                    side="BUY",
                    notional=intent.notional,
                    order_type="LIMIT",
                    limit_price=intent.limit_price,
                    leverage=2,
                    stop_loss=intent.stop_loss,
                    take_profit=intent.take_profit,
                    reduce_only=False,
                    time_in_force="GTC",
                    thesis=intent.thesis,
                    invalidation_condition=intent.invalidation_condition,
                ),
            ]
        )
        await session.commit()
        store = SqlAlchemyTestnetExecutionStore(
            session,
            model_profile="demo",
            gateway=CrashingGateway(),  # type: ignore[arg-type]
        )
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
        assert result.status == "SUBMIT_UNKNOWN"
        assert result.order_id is not None
        return result.order_id


async def _cleanup(database: Database, actor_id: str, run_id: UUID) -> None:
    async with database.session_factory() as cleanup:
        await cleanup.execute(delete(AuditEvent).where(AuditEvent.actor_id == actor_id))
        await cleanup.execute(delete(AnalysisRun).where(AnalysisRun.id == run_id))
        await cleanup.commit()


async def test_restart_resolves_a_resting_order_lost_mid_submission() -> None:
    database_url = os.getenv("TEST_DATABASE_URL")
    if database_url is None:
        pytest.skip("TEST_DATABASE_URL is not configured")
    actor_id, run_id = f"restart-open-{uuid4()}", uuid4()
    first_process = Database(database_url)
    try:
        order_id = await _crash_mid_order(first_process, actor_id, run_id)
        await first_process.dispose()  # the process dies here

        restarted = Database(database_url)  # fresh engine and session: a real restart
        gateway = RestartedGateway(order_status="open")
        async with restarted.session_factory() as session:
            store = SqlAlchemyTestnetExecutionStore(
                session,
                model_profile="demo",
                gateway=gateway,  # type: ignore[arg-type]
            )
            report = await store.reconcile(actor_id)
            order = await session.get(OrderRecord, order_id)
            assert order is not None
            await session.refresh(order)
            assert gateway.client_id == order.client_order_id
            assert order.state == OrderState.ACKNOWLEDGED.value
            assert order.venue_order_id == "9001"
            assert report.differences == ()
        await restarted.dispose()
    finally:
        cleanup_db = Database(database_url)
        await _cleanup(cleanup_db, actor_id, run_id)
        await cleanup_db.dispose()


async def test_restart_resolves_a_filled_order_and_attaches_protection() -> None:
    database_url = os.getenv("TEST_DATABASE_URL")
    if database_url is None:
        pytest.skip("TEST_DATABASE_URL is not configured")
    actor_id, run_id = f"restart-filled-{uuid4()}", uuid4()
    first_process = Database(database_url)
    try:
        order_id = await _crash_mid_order(first_process, actor_id, run_id)
        await first_process.dispose()

        restarted = Database(database_url)
        fill = {
            "oid": 9001,
            "coin": "BTC",
            "side": "B",
            "sz": "0.02",
            "px": "50000",
            "fee": "0.1",
            "time": int(time.time() * 1000),
            "hash": "0xabc",
            "tid": 42,
        }
        gateway = RestartedGateway(order_status="filled", fills=[fill])
        async with restarted.session_factory() as session:
            store = SqlAlchemyTestnetExecutionStore(
                session,
                model_profile="demo",
                gateway=gateway,  # type: ignore[arg-type]
            )
            await store.reconcile(actor_id)
            order = await session.get(OrderRecord, order_id)
            assert order is not None
            await session.refresh(order)
            assert order.state == OrderState.FILLED.value
            assert order.venue_order_id == "9001"
            run = await session.get(AnalysisRun, run_id)
            assert run is not None
            await session.refresh(run)
            assert (run.status, run.proposal_disposition) == ("FILLED", "EXECUTED")
            assert (
                await session.scalar(select(FillRecord).where(FillRecord.order_id == order_id))
                is not None
            )
            assert gateway.triggers == ["sl", "tp"]  # no filled position is left unprotected
        await restarted.dispose()
    finally:
        cleanup_db = Database(database_url)
        await _cleanup(cleanup_db, actor_id, run_id)
        await cleanup_db.dispose()


async def test_restart_reports_but_never_resubmits_an_order_the_venue_does_not_know() -> None:
    database_url = os.getenv("TEST_DATABASE_URL")
    if database_url is None:
        pytest.skip("TEST_DATABASE_URL is not configured")
    actor_id, run_id = f"restart-unknown-{uuid4()}", uuid4()
    first_process = Database(database_url)
    try:
        order_id = await _crash_mid_order(first_process, actor_id, run_id)
        await first_process.dispose()

        restarted = Database(database_url)
        gateway = RestartedGateway(order_status="open")
        gateway.query_by_client_id = lambda client_id: {"status": "unknownOid"}  # type: ignore[method-assign]
        async with restarted.session_factory() as session:
            store = SqlAlchemyTestnetExecutionStore(
                session,
                model_profile="demo",
                gateway=gateway,  # type: ignore[arg-type]
            )
            report = await store.reconcile(actor_id)
            order = await session.get(OrderRecord, order_id)
            assert order is not None
            await session.refresh(order)
            assert order.state == OrderState.SUBMIT_UNKNOWN.value
            assert not report.healthy
            assert report.differences[0].startswith("AMBIGUOUS_SUBMISSION:")
        await restarted.dispose()
    finally:
        cleanup_db = Database(database_url)
        await _cleanup(cleanup_db, actor_id, run_id)
        await cleanup_db.dispose()
