import secrets
from collections.abc import Awaitable, Callable
from enum import StrEnum
from typing import Annotated

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from perpatrader.domain.common import DomainModel

# The single desk principal. Venue ledgers and the kill switch are keyed by actor, so the CLI
# must act as this same principal or its kill/re-arm would never reach the UI trader's desk.
DESK_ACTOR_ID = "default-trader"


class Capability(StrEnum):
    RUNS_READ = "runs:read"
    RUNS_CREATE = "runs:create"
    TRADES_APPROVE = "trades:approve"
    KILL_SWITCH_WRITE = "kill-switch:write"


class Principal(DomainModel):
    actor_id: str
    capabilities: frozenset[Capability]


bearer = HTTPBearer(auto_error=False)


async def authenticated_principal(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
) -> Principal:
    """Authenticate the bootstrap bearer and return its server-owned capabilities."""
    expected = request.app.state.settings.trader_api_token
    if (
        credentials is None
        or credentials.scheme.lower() != "bearer"
        or not secrets.compare_digest(credentials.credentials, expected)
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return Principal(
        actor_id=DESK_ACTOR_ID,
        capabilities=frozenset(
            {
                Capability.RUNS_READ,
                Capability.RUNS_CREATE,
                Capability.TRADES_APPROVE,
                Capability.KILL_SWITCH_WRITE,
            }
        ),
    )


def require_capability(capability: Capability) -> Callable[..., Awaitable[Principal]]:
    """Build a FastAPI dependency that returns the principal or rejects the route."""

    async def dependency(
        principal: Annotated[Principal, Depends(authenticated_principal)],
    ) -> Principal:
        if capability not in principal.capabilities:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Capability denied")
        return principal

    return dependency
