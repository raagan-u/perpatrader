import pytest
from httpx import ASGITransport, AsyncClient

from perpatrader.config import Settings
from perpatrader.main import create_app


@pytest.mark.asyncio
async def test_copilot_query_requires_authentication_and_exposes_no_write_method() -> None:
    application = create_app(Settings(market_live_enabled=False))
    async with AsyncClient(
        transport=ASGITransport(app=application), base_url="http://test"
    ) as client:
        response = await client.post(
            "/api/v1/copilot/query", json={"question": "Show open orders"}
        )

    assert response.status_code == 401
    operations = application.openapi()["paths"]["/api/v1/copilot/query"]
    assert set(operations) == {"post"}
