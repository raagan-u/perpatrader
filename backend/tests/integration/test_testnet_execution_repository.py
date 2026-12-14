import os
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from uuid import uuid4

import pytest
from sqlalchemy import delete, select

from perpatrader.application.execution import ApprovalAction, ApprovalCommand, ExecutionCandidate
from perpatrader.domain.orders import OrderIntent, OrderState, OrderType, Side, TimeInForce
from perpatrader.domain.risk import GateDecision
from perpatrader.infrastructure.db import Database
from perpatrader.infrastructure.db.latency_repository import SqlAlchemyLatencyReader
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


class FakeTestnetGateway:
    def __init__(self) -> None:
        self.triggers: list[str] = []

    def metadata(self, symbol: str) -> HyperliquidSymbolMetadata:
        return HyperliquidSymbolMetadata(symbol=symbol, size_decimals=5, max_leverage=40)

    def place_limit(self, **kwargs: Any) -> HyperliquidOrderAck:
        return HyperliquidOrderAck(
            venue_order_id="7001",
            status="FILLED",
            filled_quantity=Decimal(str(kwargs["quantity"])),
            average_fill_price=Decimal(str(kwargs["price"])),
            raw={},
        )

    def place_trigger(self, **kwargs: Any) -> HyperliquidOrderAck:
        self.triggers.append(str(kwargs["kind"]))
        return HyperliquidOrderAck(
            venue_order_id=f"trigger-{kwargs['kind']}",
            status="ACKNOWLEDGED",
            filled_quantity=Decimal("0"),
            average_fill_price=None,
            raw={},
        )


async def test_filled_testnet_entry_persists_fill_and_both_venue_protections() -> None:
    database_url = os.getenv("TEST_DATABASE_URL")
    if database_url is None:
        pytest.skip("TEST_DATABASE_URL is not configured")
    actor_id = f"testnet-execution-{uuid4()}"
    run_id = uuid4()
    intent = OrderIntent(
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
        thesis="Testnet integration fixture",
        invalidation_condition="Protective stop",
    )
    now = datetime.now(UTC)
    database = Database(database_url)
    try:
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
            latency_reader = SqlAlchemyLatencyReader(session)
            testnet_before = (await latency_reader.report("TESTNET")).count
            paper_before = (await latency_reader.report("PAPER")).count
            gateway = FakeTestnetGateway()
            store = SqlAlchemyTestnetExecutionStore(
                session,
                model_profile="demo",
                gateway=gateway,  # type: ignore[arg-type]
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
            assert result.status == "FILLED"
            assert gateway.triggers == ["sl", "tp"]
            rows = (
                await session.scalars(select(OrderRecord).where(OrderRecord.run_id == run_id))
            ).all()
            assert {row.purpose for row in rows} == {"ENTRY", "STOP", "TAKE_PROFIT"}
            entry = next(row for row in rows if row.purpose == "ENTRY")
            assert entry.state == OrderState.FILLED.value
            assert entry.venue_order_id == "7001"
            assert entry.market_data_at == now
            assert entry.latency_ms is not None and entry.latency_ms >= 0
            # The measured order lands in its own network's report and never in another's.
            assert (await latency_reader.report("TESTNET")).count == testnet_before + 1
            assert (await latency_reader.report("PAPER")).count == paper_before
            assert (
                await session.scalar(select(FillRecord).where(FillRecord.order_id == entry.id))
                is not None
            )
    finally:
        async with database.session_factory() as cleanup:
            await cleanup.execute(delete(AuditEvent).where(AuditEvent.actor_id == actor_id))
            await cleanup.execute(delete(AnalysisRun).where(AnalysisRun.id == run_id))
            await cleanup.commit()
        await database.dispose()
