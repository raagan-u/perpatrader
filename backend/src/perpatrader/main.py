from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from pydantic import BaseModel

from perpatrader.api.market import router as market_router
from perpatrader.api.runs import router as runs_router
from perpatrader.config import Settings, get_settings
from perpatrader.infrastructure.db import Database
from perpatrader.infrastructure.hyperliquid import HyperliquidMarketSource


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
    application.state.settings = resolved_settings
    application.state.database = Database(
        resolved_settings.database_url, echo=resolved_settings.app_env == "development-sql"
    )
    application.state.market_source = HyperliquidMarketSource(
        base_url=resolved_settings.hyperliquid_api_url,
        network="MAINNET",
        timeout_seconds=resolved_settings.hyperliquid_timeout_seconds,
    )
    application.include_router(market_router)
    application.include_router(runs_router)

    @application.get("/health", response_model=HealthResponse, tags=["operations"])
    async def health() -> HealthResponse:
        return HealthResponse(status="ok", service="api")

    return application


app = create_app()
