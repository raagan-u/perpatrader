from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from perpatrader.api.desk import router as desk_router
from perpatrader.api.market import router as market_router
from perpatrader.api.runs import router as runs_router
from perpatrader.config import Settings, get_settings
from perpatrader.infrastructure.db import Database
from perpatrader.infrastructure.hyperliquid import HyperliquidMarketSource
from perpatrader.infrastructure.hyperliquid_execution import HyperliquidTestnetGateway
from perpatrader.infrastructure.models import DemoStructuredProvider, OpenRouterStructuredProvider


class HealthResponse(BaseModel):
    status: str
    service: str


def create_app(settings: Settings | None = None) -> FastAPI:
    resolved_settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        yield
        await application.state.database.dispose()

    application = FastAPI(title="Perp Trading Desk API", version="0.1.0", lifespan=lifespan)
    application.add_middleware(
        CORSMiddleware,
        allow_origins=["http://localhost:3000", "http://127.0.0.1:3000"],
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "Last-Event-ID"],
    )
    application.state.settings = resolved_settings
    application.state.database = Database(
        resolved_settings.database_url, echo=resolved_settings.app_env == "development-sql"
    )
    application.state.market_source = HyperliquidMarketSource(
        base_url=resolved_settings.hyperliquid_api_url,
        network="MAINNET",
        timeout_seconds=resolved_settings.hyperliquid_timeout_seconds,
    )
    application.state.model_provider = (
        OpenRouterStructuredProvider(
            api_key=resolved_settings.openrouter_api_key,
            model=resolved_settings.openrouter_model,
            base_url=resolved_settings.openrouter_base_url,
            timeout_seconds=resolved_settings.model_timeout_seconds,
            role_models=resolved_settings.openrouter_role_models,
        )
        if resolved_settings.openrouter_api_key
        else DemoStructuredProvider()
    )
    application.state.testnet_gateway = None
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

    @application.get("/health", response_model=HealthResponse, tags=["operations"])
    async def health() -> HealthResponse:
        return HealthResponse(status="ok", service="api")

    return application


app = create_app()
