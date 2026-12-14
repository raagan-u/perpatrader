from uuid import UUID, uuid4

import pytest

from perpatrader.application.auto_approval import auto_approve
from perpatrader.application.execution import ApprovalAction, ApprovalCommand, ApprovalResult


class RecordingApprover:
    def __init__(self, *, error: Exception | None = None) -> None:
        self.error = error
        self.calls: list[tuple[UUID, ApprovalCommand, str]] = []

    async def decide(
        self, run_id: UUID, command: ApprovalCommand, *, actor_id: str
    ) -> ApprovalResult | None:
        self.calls.append((run_id, command, actor_id))
        if self.error is not None:
            raise self.error
        return None


@pytest.mark.asyncio
async def test_auto_mode_approves_through_the_normal_path_as_a_marked_actor() -> None:
    approver, run_id = RecordingApprover(), uuid4()
    await auto_approve(approver, run_id, requested_by="default-trader")
    assert approver.calls == [
        (run_id, ApprovalCommand(action=ApprovalAction.APPROVE), "auto:default-trader")
    ]


@pytest.mark.asyncio
async def test_a_refusal_never_fails_the_analysis_that_produced_the_proposal() -> None:
    approver = RecordingApprover(error=ValueError("risk gate rejected"))
    assert await auto_approve(approver, uuid4(), requested_by="t") is None
    assert len(approver.calls) == 1
