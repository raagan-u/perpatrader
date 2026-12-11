from decimal import Decimal
from typing import Protocol

from pydantic import AwareDatetime, Field

from perpatrader.domain.common import DomainModel


class CandleObservation(DomainModel):
    source_id: str
    symbol: str
    interval: str
    open_time: AwareDatetime
    close_time: AwareDatetime
    available_at: AwareDatetime
    ingested_at: AwareDatetime
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    volume: Decimal
    trade_count: int = Field(ge=0)
    is_final: bool


class FundingObservation(DomainModel):
    source_id: str
    symbol: str
    event_time: AwareDatetime
    available_at: AwareDatetime
    ingested_at: AwareDatetime
    rate: Decimal
    premium: Decimal


class PerpContextObservation(DomainModel):
    source_id: str
    symbol: str
    observed_at: AwareDatetime
    available_at: AwareDatetime
    ingested_at: AwareDatetime
    mark_price: Decimal
    oracle_price: Decimal
    mid_price: Decimal | None
    funding_rate: Decimal
    open_interest: Decimal
    day_notional_volume: Decimal


class BookLevel(DomainModel):
    price: Decimal
    size: Decimal
    order_count: int = Field(ge=0)


class OrderBookObservation(DomainModel):
    source_id: str
    symbol: str
    observed_at: AwareDatetime
    available_at: AwareDatetime
    ingested_at: AwareDatetime
    bids: tuple[BookLevel, ...]
    asks: tuple[BookLevel, ...]


class MarketEvidenceBatch(DomainModel):
    source: str
    network: str
    symbol: str
    collected_at: AwareDatetime
    candles: tuple[CandleObservation, ...]
    funding: tuple[FundingObservation, ...]
    context: PerpContextObservation
    order_book: OrderBookObservation

    @property
    def completed_candles(self) -> tuple[CandleObservation, ...]:
        return tuple(candle for candle in self.candles if candle.is_final)

    @property
    def forming_candle(self) -> CandleObservation | None:
        return next((candle for candle in reversed(self.candles) if not candle.is_final), None)


class PointInTimeMarketData(DomainModel):
    source: str
    network: str
    symbol: str
    as_of: AwareDatetime
    candles: tuple[CandleObservation, ...]
    forming_candle: CandleObservation | None
    funding: tuple[FundingObservation, ...]
    context: PerpContextObservation | None
    oi_baseline: PerpContextObservation | None
    order_book: OrderBookObservation | None


class HistoricalMarketSource(Protocol):
    async def collect(self, symbol: str) -> MarketEvidenceBatch: ...


class MarketDataRepository(Protocol):
    async def store(self, batch: MarketEvidenceBatch) -> None: ...


class PointInTimeMarketRepository(Protocol):
    async def load_as_of(
        self, *, symbol: str, network: str, as_of: AwareDatetime
    ) -> PointInTimeMarketData: ...
