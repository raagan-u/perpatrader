import asyncio
import logging

from perpatrader.domain.market import (
    HistoricalMarketSource,
    MarketDataRepository,
    MarketEvidenceBatch,
    SentimentSource,
)

logger = logging.getLogger(__name__)


class CollectMarketEvidenceService:
    """Collect normalized venue evidence and persist it before a run freezes time."""
    def __init__(
        self,
        source: HistoricalMarketSource,
        repository: MarketDataRepository,
        sentiment_source: SentimentSource | None = None,
    ) -> None:
        self.source = source
        self.repository = repository
        self.sentiment_source = sentiment_source

    async def collect(self, symbol: str) -> MarketEvidenceBatch:
        """Called by the collect route; return the same batch written to storage."""
        normalized_symbol = symbol.upper()
        market_task = asyncio.create_task(self.source.collect(normalized_symbol))
        sentiment_task = (
            asyncio.create_task(self.sentiment_source.collect())
            if self.sentiment_source is not None
            else None
        )
        batch = await market_task
        if sentiment_task is not None:
            try:
                sentiment = await sentiment_task
            except Exception:
                logger.warning("sentiment_collection_failed", exc_info=True)
            else:
                batch = batch.model_copy(update={"sentiment": sentiment})
        await self.repository.store(batch)
        return batch
