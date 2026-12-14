from datetime import UTC, datetime
from decimal import Decimal
from uuid import uuid4

import pytest

from perpatrader.application.alerts import AlertKind
from perpatrader.application.execution import (
    ApprovalAction,
    ApprovalCommand,
    ApprovalExecutionService,
    ApprovalResult,
    ExecutionCandidate,
)
from perpatrader.domain.orders import OrderIntent, OrderType, Side, TimeInForce
from perpatrader.domain.risk import GateDecision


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
        thesis="fixture",
        invalidation_condition="stop",
    )


class FakeStore:
    def __init__(self, *, killed: bool = False) -> None:
        now = datetime.now(UTC)
        self.candidate = ExecutionCandidate(
            intent=_intent(),
            mark_price=Decimal("50000"),
            market_available_at=now,
            daily_pnl=Decimal("0"),
            current_position_notional=Decimal("0"),
            total_exposure=Decimal("0"),
            account_available_at=now,
            kill_switch_active=killed,
        )
        self.gate: GateDecision | None = None

    async def load_candidate(self, run_id: object, actor_id: str) -> ExecutionCandidate:
        return self.candidate

    async def reject(
        self, run_id: object, candidate: ExecutionCandidate, command: ApprovalCommand, actor_id: str
    ) -> ApprovalResult:
        return ApprovalResult(
            run_id=uuid4(),
            status="REJECTED",
            intent=candidate.intent,
            gate=None,
            order_id=None,
            fill_id=None,
            message="rejected",
        )

    async def execute(
        self,
        run_id: object,
        candidate: ExecutionCandidate,
        intent: OrderIntent,
        command: ApprovalCommand,
        gate: GateDecision,
        actor_id: str,
    ) -> ApprovalResult:
        self.gate = gate
        return ApprovalResult(
            run_id=uuid4(),
            status="FILLED" if gate.passed else "GATE_REJECTED",
            intent=intent,
            gate=gate,
            order_id=None,
            fill_id=None,
            message="evaluated",
        )

    async def desk(self, actor_id: str, *, model_profile: str) -> object:
        raise NotImplementedError

    async def set_kill_switch(
        self, actor_id: str, *, active: bool, flatten_positions: bool = False
    ) -> object:
        raise NotImplementedError


@pytest.mark.asyncio
async def test_size_down_creates_revision_and_passes_gate() -> None:
    store = FakeStore()
    service = ApprovalExecutionService(store)  # type: ignore[arg-type]
    result = await service.decide(
        uuid4(),
        ApprovalCommand(action=ApprovalAction.APPROVE, notional=Decimal("750")),
        actor_id="trader",
    )
    assert result is not None
    assert result.intent.notional == Decimal("750")
    assert result.intent.revision == 2
    assert result.gate is not None and result.gate.passed


@pytest.mark.asyncio
async def test_kill_switch_blocks_approved_entry() -> None:
    store = FakeStore(killed=True)
    service = ApprovalExecutionService(store)  # type: ignore[arg-type]
    result = await service.decide(
        uuid4(), ApprovalCommand(action=ApprovalAction.APPROVE), actor_id="trader"
    )
    assert result is not None and result.gate is not None
    assert not result.gate.passed
    assert (
        next(check for check in result.gate.checks if check.code.value == "OPERATING_STATE").passed
        is False
    )


@pytest.mark.asyncio
async def test_approval_cannot_enlarge_proposal() -> None:
    service = ApprovalExecutionService(FakeStore())  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="cannot enlarge"):
        await service.decide(
            uuid4(),
            ApprovalCommand(action=ApprovalAction.APPROVE, notional=Decimal("1001")),
            actor_id="trader",
        )


class RecordingAlerter:
    def __init__(self, *, fail: bool = False) -> None:
        self.sent: list[tuple[str, str, str]] = []
        self.fail = fail

    async def send(self, kind: AlertKind, *, network: str, message: str) -> None:
        if self.fail:
            raise RuntimeError("webhook down")
        self.sent.append((kind.value, network, message))


@pytest.mark.asyncio
async def test_gate_rejection_alert_names_the_network() -> None:
    alerter = RecordingAlerter()
    service = ApprovalExecutionService(FakeStore(killed=True), alerter=alerter)  # type: ignore[arg-type]
    await service.decide(uuid4(), ApprovalCommand(action=ApprovalAction.APPROVE), actor_id="trader")
    assert [(kind, network) for kind, network, _ in alerter.sent] == [("GATE_REJECTION", "PAPER")]


@pytest.mark.asyncio
async def test_alert_channel_outage_never_blocks_the_decision() -> None:
    service = ApprovalExecutionService(
        FakeStore(killed=True),  # type: ignore[arg-type]
        alerter=RecordingAlerter(fail=True),
    )
    result = await service.decide(
        uuid4(), ApprovalCommand(action=ApprovalAction.APPROVE), actor_id="trader"
    )
    assert result is not None and result.status == "GATE_REJECTED"
