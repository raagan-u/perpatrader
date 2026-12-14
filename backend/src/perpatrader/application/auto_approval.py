import logging
from typing import Protocol
from uuid import UUID

from perpatrader.application.execution import ApprovalAction, ApprovalCommand, ApprovalResult
from perpatrader.observability import log_event

logger = logging.getLogger(__name__)

AUTO_ACTOR_PREFIX = "auto:"


class Approver(Protocol):
    async def decide(
        self, run_id: UUID, command: ApprovalCommand, *, actor_id: str
    ) -> ApprovalResult | None: ...


async def auto_approve(
    service: Approver, run_id: UUID, *, requested_by: str
) -> ApprovalResult | None:
    """Approve a fresh proposal on the operator's behalf; the code-only gate still decides.

    Only the operator's `APPROVAL_MODE=auto` setting reaches this. The audit actor is prefixed
    `auto:` so automatic orders are never mistaken for a person's click. A refusal (for example a
    limit, the kill switch or stale data) is logged and left in the run history; it never fails the
    analysis that produced the proposal.
    """
    actor_id = f"{AUTO_ACTOR_PREFIX}{requested_by}"
    log_event(logger, "auto_approval_requested", run_id=str(run_id), actor_id=actor_id)
    try:
        return await service.decide(
            run_id, ApprovalCommand(action=ApprovalAction.APPROVE), actor_id=actor_id
        )
    except ValueError as exc:
        logger.warning(
            "auto_approval_refused",
            extra={"event": "auto_approval_refused", "run_id": str(run_id), "reason": str(exc)},
        )
        return None
