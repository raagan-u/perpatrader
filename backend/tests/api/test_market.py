from datetime import UTC, datetime
from decimal import Decimal

import pytest
from httpx import ASGITransport, AsyncClient

from perpatrader.api.dependencies import get_live_market_reader
from perpatrader.config import Settings
from perpatrader.domain.market import LiveMarketQuote
from perpatrader.main import create_app


class FakeLiveMarketReader:
    async def latest_quote(self, *, symbol: str, network: str) -> LiveMarketQuote | None:
        now = datetime(2026, 12, 13, 12, 0, tzinfo=UTC)
        return LiveMarketQuote(
            source="HYPERLIQUID",
            network=network,
            symbol=symbol,
            observed_at=now,
            available_at=now,
            mark_price=Decimal("90123.5"),
            oracle_price=Decimal("90120"),
            mid_price=Decimal("90123.25"),
            funding_rate=Decimal("0.000012"),
            open_interest=Decimal("14500.25"),
        )


def fake_live_market_reader() -> FakeLiveMarketReader:
    return FakeLiveMarketReader()


@pytest.mark.asyncio
async def test_latest_quote_is_authenticated_and_returns_live_mark() -> None:
    application = create_app(Settings(market_live_enabled=False))
    application.dependency_overrides[get_live_market_reader] = fake_live_market_reader
    async with AsyncClient(
        transport=ASGITransport(app=application), base_url="http://test"
    ) as client:
        unauthorized = await client.get("/api/v1/market/BTC/quote")
        response = await client.get(
            "/api/v1/market/BTC/quote",
            headers={"Authorization": "Bearer dev-trader-token"},
        )

    assert unauthorized.status_code == 401
    assert response.status_code == 200
    assert response.json()["mark_price"] == "90123.5"
    assert response.json()["symbol"] == "BTC"
