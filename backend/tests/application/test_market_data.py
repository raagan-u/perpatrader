from typing import Any

import pytest

from perpatrader.application.market_data import CollectMarketEvidenceService
from perpatrader.domain.market import MarketEvidenceBatch


class StubMarketSource:
    async def collect(self, symbol: str) -> MarketEvidenceBatch:
        return MarketEvidenceBatch.model_construct(symbol=symbol, sentiment=None)


class FailingSentimentSource:
    async def collect(self) -> Any:
        raise RuntimeError("optional provider unavailable")


class RecordingRepository:
    stored: MarketEvidenceBatch | None = None

    async def store(self, batch: MarketEvidenceBatch) -> None:
        self.stored = batch

    async def store_live(self, update: Any) -> None:
        raise AssertionError(f"unexpected live update: {update}")


@pytest.mark.asyncio
async def test_sentiment_failure_does_not_block_market_collection() -> None:
    repository = RecordingRepository()
    service = CollectMarketEvidenceService(
        StubMarketSource(),
        repository,
        FailingSentimentSource(),
    )

    result = await service.collect("btc")

    assert result.symbol == "BTC"
    assert result.sentiment is None
    assert repository.stored is result
