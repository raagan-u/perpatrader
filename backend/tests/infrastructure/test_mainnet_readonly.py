from decimal import Decimal
from typing import Any
from uuid import uuid4

import pytest

from perpatrader.application.execution import (
    ApprovalAction,
    ApprovalCommand,
    ApprovalExecutionService,
    MainnetLockedError,
    ReducePositionCommand,
)
from perpatrader.domain.risk import Network
from perpatrader.infrastructure.db.mainnet_execution_repository import (
    MainnetReadOnlyExecutionStore,
)
from perpatrader.infrastructure.hyperliquid_readonly import HyperliquidMainnetReadOnlyGateway

ADDRESS = "0x3333333333333333333333333333333333333333"


class FakeInfo:
    def __init__(self, *, with_position: bool = False) -> None:
        self.with_position = with_position
        self.calls: list[str] = []

    def user_state(self, address: str) -> dict[str, Any]:
        self.calls.append(f"user_state:{address}")
        positions = (
            [
                {
                    "position": {
                        "coin": "BTC",
                        "szi": "0.01",
                        "entryPx": "90000",
                        "positionValue": "905",
                        "unrealizedPnl": "5",
                        "leverage": {"value": 2},
                    }
                }
            ]
            if self.with_position
            else []
        )
        return {
            "marginSummary": {"accountValue": "250.5"},
            "withdrawable": "200",
            "assetPositions": positions,
        }

    def frontend_open_orders(self, address: str) -> list[dict[str, Any]]:
        self.calls.append(f"open_orders:{address}")
        return [{"coin": "ETH", "oid": 1}] if self.with_position else []


def _service(info: FakeInfo) -> ApprovalExecutionService:
    gateway = HyperliquidMainnetReadOnlyGateway(
        account_address=ADDRESS,
        timeout_seconds=5,
        info=info,  # type: ignore[arg-type]
    )
    return ApprovalExecutionService(
        MainnetReadOnlyExecutionStore(gateway=gateway), network=Network.MAINNET
    )


def test_gateway_has_no_exchange_client_or_signer() -> None:
    gateway = HyperliquidMainnetReadOnlyGateway(
        account_address=ADDRESS,
        timeout_seconds=5,
        info=FakeInfo(),  # type: ignore[arg-type]
    )
    assert not hasattr(gateway, "exchange")
    assert not hasattr(gateway, "wallet_address")


@pytest.mark.asyncio
async def test_desk_reads_the_real_account_and_reports_trading_blocked() -> None:
    info = FakeInfo(with_position=True)
    desk = await _service(info).store.desk("trader", model_profile="demo")
    assert desk.network is Network.MAINNET
    assert desk.account.equity == Decimal("250.5")
    assert desk.account.kill_switch_active is True
    assert [p.symbol for p in desk.positions] == ["BTC"]
    assert info.calls == [f"user_state:{ADDRESS}"]


@pytest.mark.asyncio
async def test_every_write_is_refused_while_mainnet_is_locked() -> None:
    service = _service(FakeInfo())
    with pytest.raises(MainnetLockedError, match="MAINNET is locked"):
        await service.decide(uuid4(), ApprovalCommand(action=ApprovalAction.APPROVE), actor_id="t")
    with pytest.raises(MainnetLockedError):
        await service.decide(uuid4(), ApprovalCommand(action=ApprovalAction.REJECT), actor_id="t")
    with pytest.raises(MainnetLockedError):
        await service.reduce_position(
            "BTC", ReducePositionCommand(fraction=Decimal("0.5")), actor_id="t"
        )


@pytest.mark.asyncio
async def test_kill_switch_can_arm_but_nothing_can_unlock_mainnet() -> None:
    service = _service(FakeInfo())
    armed = await service.set_kill_switch("t", active=True, flatten=False)
    assert armed.account.kill_switch_active is True
    with pytest.raises(MainnetLockedError):
        await service.set_kill_switch("t", active=False, flatten=False)
    with pytest.raises(MainnetLockedError):
        await service.set_kill_switch("t", active=True, flatten=True)


@pytest.mark.asyncio
async def test_reconciliation_reports_activity_it_did_not_create() -> None:
    report = await _service(FakeInfo(with_position=True)).store.reconcile("t")
    assert not report.healthy
    assert report.differences == (
        "EXTERNAL_MAINNET_POSITION:BTC",
        "EXTERNAL_MAINNET_ORDER:ETH",
    )


def test_mainnet_limits_are_tighter_than_paper_and_testnet() -> None:
    mainnet = _service(FakeInfo()).limits()
    paper = ApprovalExecutionService(
        MainnetReadOnlyExecutionStore(gateway=None),  # type: ignore[arg-type]
        network=Network.PAPER,
    ).limits()
    assert mainnet.network is Network.MAINNET
    assert mainnet.max_order_notional < paper.max_order_notional
    assert mainnet.max_total_exposure < paper.max_total_exposure
    assert mainnet.max_leverage < paper.max_leverage
