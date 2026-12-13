import pytest
from httpx import ASGITransport, AsyncClient

from perpatrader.config import Settings
from perpatrader.main import app, create_app


@pytest.mark.asyncio
async def test_health() -> None:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/health", headers={"X-Request-ID": "health-test-request"})

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "service": "api"}
    assert response.headers["X-Request-ID"] == "health-test-request"


@pytest.mark.asyncio
async def test_live_market_status_reports_disabled_feed() -> None:
    test_app = create_app(Settings(market_live_enabled=False))
    async with AsyncClient(transport=ASGITransport(app=test_app), base_url="http://test") as client:
        response = await client.get(
            "/api/v1/market/live/status",
            headers={"Authorization": "Bearer dev-trader-token"},
        )

    assert response.status_code == 200
    assert response.json()["state"] == "DISABLED"
    assert response.json()["symbols"] == ["BTC", "ETH", "SOL"]
