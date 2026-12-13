from perpatrader.domain.market import (
    HistoricalMarketSource,
    MarketDataRepository,
    MarketEvidenceBatch,
)


class CollectMarketEvidenceService:
    """Collect normalized venue evidence and persist it before a run freezes time."""
    def __init__(
        self,
        source: HistoricalMarketSource,
        repository: MarketDataRepository,
    ) -> None:
        self.source = source
        self.repository = repository

    async def collect(self, symbol: str) -> MarketEvidenceBatch:
        """Called by the collect route; return the same batch written to storage."""
        normalized_symbol = symbol.upper()
        batch = await self.source.collect(normalized_symbol)
        await self.repository.store(batch)
        return batch
