import asyncio
import logging

from perpatrader.domain.market import (
    HistoricalMarketSource,
    MarketDataRepository,
    MarketEvidenceBatch,
    SentimentEvidenceBatch,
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
        if self.sentiment_source is None:
            batch = await self.source.collect(normalized_symbol)
        else:
            batch, sentiment = await asyncio.gather(
                self.source.collect(normalized_symbol),
                self._collect_sentiment(),
            )
            if sentiment is not None:
                batch = batch.model_copy(update={"sentiment": sentiment})
        await self.repository.store(batch)
        return batch

    async def _collect_sentiment(self) -> SentimentEvidenceBatch | None:
        if self.sentiment_source is None:  # pragma: no cover - guarded by collect
            return None
        try:
            return await self.sentiment_source.collect()
        except Exception:
            logger.warning("sentiment_collection_failed", exc_info=True)
            return None
