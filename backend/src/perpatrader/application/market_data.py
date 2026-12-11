from perpatrader.domain.market import (
    HistoricalMarketSource,
    MarketDataRepository,
    MarketEvidenceBatch,
)


class CollectMarketEvidenceService:
    def __init__(
        self,
        source: HistoricalMarketSource,
        repository: MarketDataRepository,
    ) -> None:
        self.source = source
        self.repository = repository

    async def collect(self, symbol: str) -> MarketEvidenceBatch:
        normalized_symbol = symbol.upper()
        batch = await self.source.collect(normalized_symbol)
        await self.repository.store(batch)
        return batch
