from datetime import UTC, datetime
from decimal import Decimal

import httpx
import pytest

from perpatrader.infrastructure.coinmarketcap import CoinMarketCapSentimentSource


@pytest.mark.asyncio
async def test_collects_public_sentiment_context() -> None:
    now = datetime(2026, 12, 14, 1, 0, tzinfo=UTC)

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/v3/fear-and-greed/historical"):
            assert request.url.params["limit"] == "8"
            return httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "value": 24,
                            "value_classification": "Fear",
                            "timestamp": "1797206400",
                        }
                    ]
                },
            )
        return httpx.Response(
            200,
            json={
                "data": {
                    "btc_dominance": 58.25,
                    "btc_dominance_24h_percentage_change": -0.4,
                    "last_updated": "2026-12-14T00:59:00Z",
                    "quote": {"USD": {"total_market_cap": 3_250_000_000_000}},
                }
            },
        )

    source = CoinMarketCapSentimentSource(
        base_url="https://pro-api.coinmarketcap.com/public-api",
        timeout_seconds=2,
        clock=lambda: now,
        transport=httpx.MockTransport(handler),
    )

    result = await source.collect()

    assert result.source == "COINMARKETCAP"
    assert result.fear_greed[0].value == 24
    assert result.fear_greed[0].available_at == now
    assert result.global_metrics is not None
    assert result.global_metrics.btc_dominance == Decimal("58.25")
    assert result.global_metrics.btc_dominance_change_24h == Decimal("-0.4")


@pytest.mark.asyncio
async def test_rejects_malformed_public_response() -> None:
    source = CoinMarketCapSentimentSource(
        base_url="https://example.test",
        timeout_seconds=2,
        transport=httpx.MockTransport(lambda _request: httpx.Response(200, json={})),
    )

    with pytest.raises(ValueError, match="data list"):
        await source.collect()
