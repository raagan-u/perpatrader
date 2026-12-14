import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from time import monotonic

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from starlette.middleware.base import RequestResponseEndpoint
from starlette.responses import Response

from perpatrader.api.copilot import router as copilot_router
from perpatrader.api.desk import router as desk_router
from perpatrader.api.market import router as market_router
from perpatrader.api.runs import router as runs_router
from perpatrader.application.alerts import NullAlerter
from perpatrader.application.execution import MainnetLockedError
from perpatrader.config import Settings, get_settings
from perpatrader.domain.market import LiveMarketUpdate
from perpatrader.infrastructure.alerts import DiscordWebhookAlerter
from perpatrader.infrastructure.coinmarketcap import CoinMarketCapSentimentSource
from perpatrader.infrastructure.db import Database
from perpatrader.infrastructure.db.market_repository import SqlAlchemyMarketDataRepository
from perpatrader.infrastructure.hyperliquid import HyperliquidMarketSource
from perpatrader.infrastructure.hyperliquid_execution import HyperliquidTestnetGateway
from perpatrader.infrastructure.hyperliquid_live import HyperliquidLiveMarketFeed
from perpatrader.infrastructure.hyperliquid_readonly import HyperliquidMainnetReadOnlyGateway
from perpatrader.infrastructure.models import DemoStructuredProvider, OpenRouterStructuredProvider
from perpatrader.observability import (
    bind_request_id,
    configure_logging,
    current_request_id,
    log_event,
    reset_request_id,
)

logger = logging.getLogger(__name__)


class HealthResponse(BaseModel):
    status: str
    service: str


def create_app(settings: Settings | None = None) -> FastAPI:
    """Compose runtime adapters; ASGI servers and tests call this to obtain the API."""
    resolved_settings = settings or get_settings()
    configure_logging(resolved_settings.log_level)

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        live_feed = application.state.live_market_feed
        live_task: asyncio.Task[None] | None = None
        if live_feed is not None:
            live_task = asyncio.create_task(live_feed.run(), name="hyperliquid-live-market")
        try:
            yield
        finally:
            if live_feed is not None:
                live_feed.stop()
            if live_task is not None:
                await live_task
            await application.state.database.dispose()

    application = FastAPI(title="Perp Trading Desk API", version="0.1.0", lifespan=lifespan)

    @application.middleware("http")
    async def request_logging(request: Request, call_next: RequestResponseEndpoint) -> Response:
        token = bind_request_id(request.headers.get("X-Request-ID"))
        started = monotonic()
        try:
            response = await call_next(request)
            response.headers["X-Request-ID"] = current_request_id() or ""
            log_event(
                logger,
                "http_request_completed",
                method=request.method,
                path=request.url.path,
                status_code=response.status_code,
                duration_ms=round((monotonic() - started) * 1_000, 3),
            )
            return response
        except Exception:
            logger.exception(
                "http_request_failed",
                extra={
                    "event": "http_request_failed",
                    "method": request.method,
                    "path": request.url.path,
                    "duration_ms": round((monotonic() - started) * 1_000, 3),
                },
            )
            raise
        finally:
            reset_request_id(token)

    application.add_middleware(
        CORSMiddleware,
        allow_origins=["http://localhost:3000", "http://127.0.0.1:3000"],
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "Last-Event-ID"],
    )
    application.state.settings = resolved_settings

    @application.exception_handler(MainnetLockedError)
    async def mainnet_locked(_request: Request, exc: MainnetLockedError) -> JSONResponse:
        return JSONResponse(status_code=409, content={"detail": str(exc)})

    application.state.database = Database(
        resolved_settings.database_url, echo=resolved_settings.app_env == "development-sql"
    )
    application.state.market_source = HyperliquidMarketSource(
        base_url=resolved_settings.hyperliquid_api_url,
        network="MAINNET",
        timeout_seconds=resolved_settings.hyperliquid_timeout_seconds,
    )
    application.state.sentiment_source = (
        CoinMarketCapSentimentSource(
            base_url=resolved_settings.cmc_public_api_url,
            timeout_seconds=resolved_settings.cmc_timeout_seconds,
        )
        if resolved_settings.sentiment_enabled
        else None
    )
    application.state.live_market_feed = None
    if resolved_settings.market_live_enabled:

        async def persist_live_market(update: LiveMarketUpdate) -> None:
            async with application.state.database.session_factory() as session:
                await SqlAlchemyMarketDataRepository(session).store_live(update)

        application.state.live_market_feed = HyperliquidLiveMarketFeed(
            base_url=resolved_settings.hyperliquid_api_url,
            timeout_seconds=resolved_settings.hyperliquid_timeout_seconds,
            symbols=("BTC", "ETH", "SOL"),
            persist=persist_live_market,
            stale_after_seconds=resolved_settings.market_live_stale_seconds,
            queue_size=resolved_settings.market_live_queue_size,
        )
    application.state.model_provider = (
        OpenRouterStructuredProvider(
            api_key=resolved_settings.openrouter_api_key,
            model=resolved_settings.openrouter_model,
            base_url=resolved_settings.openrouter_base_url,
            timeout_seconds=resolved_settings.model_timeout_seconds,
            max_output_tokens=resolved_settings.model_maximum_output_tokens,
            reasoning_effort=resolved_settings.openrouter_reasoning_effort,
            role_models=resolved_settings.openrouter_role_models,
        )
        if resolved_settings.openrouter_api_key
        else DemoStructuredProvider()
    )
    application.state.alerter = (
        DiscordWebhookAlerter(resolved_settings.alert_webhook_url.get_secret_value())
        if resolved_settings.alert_webhook_url is not None
        else NullAlerter()
    )
    application.state.testnet_gateway = None
    application.state.mainnet_gateway = None
    if resolved_settings.execution_network == "MAINNET":
        mainnet_address = resolved_settings.hyperliquid_mainnet_account_address
        if mainnet_address is None:  # pragma: no cover - validated settings
            raise ValueError("missing validated MAINNET account address")
        application.state.mainnet_gateway = HyperliquidMainnetReadOnlyGateway(
            account_address=mainnet_address,
            timeout_seconds=resolved_settings.hyperliquid_timeout_seconds,
        )
    if resolved_settings.execution_network == "TESTNET":
        private_key = resolved_settings.hyperliquid_testnet_private_key
        account_address = resolved_settings.hyperliquid_testnet_account_address
        if private_key is None or account_address is None:  # pragma: no cover - validated settings
            raise ValueError("missing validated TESTNET wallet configuration")
        application.state.testnet_gateway = HyperliquidTestnetGateway(
            private_key=private_key.get_secret_value(),
            account_address=account_address,
            timeout_seconds=resolved_settings.hyperliquid_timeout_seconds,
        )
    application.include_router(market_router)
    application.include_router(runs_router)
    application.include_router(desk_router)
    application.include_router(copilot_router)

    @application.get("/health", response_model=HealthResponse, tags=["operations"])
    async def health() -> HealthResponse:
        return HealthResponse(status="ok", service="api")

    return application


app = create_app()
