from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import Field, field_validator
from sqlalchemy.ext.asyncio import AsyncSession

from perpatrader.api.auth import Capability, Principal, require_capability
from perpatrader.api.dependencies import get_copilot_service, get_execution_service, get_session
from perpatrader.application.copilot import CopilotAnswer, ReadOnlyCopilotService
from perpatrader.application.execution import ApprovalExecutionService
from perpatrader.application.model_provider import ModelProviderRequestError
from perpatrader.domain.common import DomainModel
from perpatrader.domain.market import LiveMarketQuote
from perpatrader.infrastructure.db.market_repository import SqlAlchemyMarketDataRepository

router = APIRouter(prefix="/api/v1/copilot", tags=["copilot"])


class CopilotQuestion(DomainModel):
    question: str = Field(min_length=1, max_length=500)

    @field_validator("question")
    @classmethod
    def normalize_question(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("question must not be blank")
        return value


ReadPrincipal = Annotated[Principal, Depends(require_capability(Capability.RUNS_READ))]
CopilotServiceDependency = Annotated[ReadOnlyCopilotService, Depends(get_copilot_service)]
ExecutionServiceDependency = Annotated[ApprovalExecutionService, Depends(get_execution_service)]
SessionDependency = Annotated[AsyncSession, Depends(get_session)]


@router.post("/query", response_model=CopilotAnswer)
async def query_copilot(
    body: CopilotQuestion,
    principal: ReadPrincipal,
    service: CopilotServiceDependency,
    execution: ExecutionServiceDependency,
    session: SessionDependency,
    request: Request,
) -> CopilotAnswer:
    """Answer from desk state only; this route exposes no execution capability."""
    settings = request.app.state.settings
    desk = await execution.store.desk(
        principal.actor_id, model_profile=settings.active_model_profile
    )
    market = SqlAlchemyMarketDataRepository(session)
    quote_items: list[LiveMarketQuote] = []
    for symbol in ("BTC", "ETH", "SOL"):
        quote = await market.latest_quote(symbol=symbol, network="mainnet")
        if quote is not None:
            quote_items.append(quote)
    feed = request.app.state.live_market_feed.status().model_dump(mode="json")
    try:
        return await service.ask(
            body.question,
            desk=desk,
            quotes=tuple(quote_items),
            feed_status=feed,
            limits=execution.limits(),
        )
    except ModelProviderRequestError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail={
                "message": "The configured model provider rejected the copilot request.",
                "provider_status": exc.status_code,
                "provider_detail": exc.detail,
            },
        ) from exc
