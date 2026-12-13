from decimal import Decimal
from enum import StrEnum
from typing import Protocol

from pydantic import AwareDatetime, Field, model_validator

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


class FearGreedObservation(DomainModel):
    source_id: str
    observed_at: AwareDatetime
    available_at: AwareDatetime
    ingested_at: AwareDatetime
    value: int = Field(ge=0, le=100)
    classification: str


class GlobalSentimentObservation(DomainModel):
    source_id: str
    observed_at: AwareDatetime
    available_at: AwareDatetime
    ingested_at: AwareDatetime
    btc_dominance: Decimal = Field(ge=0, le=100)
    btc_dominance_change_24h: Decimal | None
    total_market_cap_usd: Decimal | None = Field(default=None, ge=0)


class SentimentEvidenceBatch(DomainModel):
    source: str
    collected_at: AwareDatetime
    fear_greed: tuple[FearGreedObservation, ...]
    global_metrics: GlobalSentimentObservation | None


class MarketEvidenceBatch(DomainModel):
    source: str
    network: str
    symbol: str
    collected_at: AwareDatetime
    candles: tuple[CandleObservation, ...]
    funding: tuple[FundingObservation, ...]
    context: PerpContextObservation
    order_book: OrderBookObservation
    sentiment: SentimentEvidenceBatch | None = None

    @property
    def completed_candles(self) -> tuple[CandleObservation, ...]:
        return tuple(candle for candle in self.candles if candle.is_final)

    @property
    def forming_candle(self) -> CandleObservation | None:
        return next((candle for candle in reversed(self.candles) if not candle.is_final), None)


class LiveMarketUpdate(DomainModel):
    """One normalized WebSocket observation ready for asynchronous persistence."""

    source: str = "HYPERLIQUID"
    network: str = "MAINNET"
    channel: str
    candle: CandleObservation | None = None
    context: PerpContextObservation | None = None
    order_book: OrderBookObservation | None = None

    @model_validator(mode="after")
    def exactly_one_observation(self) -> "LiveMarketUpdate":
        observations = (self.candle, self.context, self.order_book)
        if sum(item is not None for item in observations) != 1:
            raise ValueError("a live market update must contain exactly one observation")
        return self

    @property
    def symbol(self) -> str:
        observation = self.candle or self.context or self.order_book
        if observation is None:  # pragma: no cover - model validation owns this invariant
            raise RuntimeError("live update has no observation")
        return observation.symbol


class LiveFeedState(StrEnum):
    DISABLED = "DISABLED"
    CONNECTING = "CONNECTING"
    LIVE = "LIVE"
    RECONNECTING = "RECONNECTING"
    STALE = "STALE"
    STOPPED = "STOPPED"


class LiveFeedStatus(DomainModel):
    state: LiveFeedState
    symbols: tuple[str, ...]
    channels: tuple[str, ...]
    started_at: AwareDatetime
    last_message_at: AwareDatetime | None
    last_message_by_symbol: dict[str, AwareDatetime | None]
    reconnect_count: int = Field(ge=0)
    dropped_messages: int = Field(ge=0)
    stale_after_seconds: Decimal = Field(gt=0)
    last_error: str | None


class LiveMarketQuote(DomainModel):
    source: str
    network: str
    symbol: str
    observed_at: AwareDatetime
    available_at: AwareDatetime
    mark_price: Decimal = Field(gt=0)
    oracle_price: Decimal = Field(gt=0)
    mid_price: Decimal | None
    funding_rate: Decimal
    open_interest: Decimal = Field(ge=0)


class PointInTimeMarketData(DomainModel):
    """Evidence eligible at a run clock; preparation converts it into frozen items."""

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
    fear_greed: tuple[FearGreedObservation, ...] = ()
    global_sentiment: GlobalSentimentObservation | None = None


class HistoricalMarketSource(Protocol):
    async def collect(self, symbol: str) -> MarketEvidenceBatch: ...


class SentimentSource(Protocol):
    async def collect(self) -> SentimentEvidenceBatch: ...


class MarketDataRepository(Protocol):
    async def store(self, batch: MarketEvidenceBatch) -> None: ...

    async def store_live(self, update: LiveMarketUpdate) -> None: ...


class LiveMarketReader(Protocol):
    async def latest_quote(self, *, symbol: str, network: str) -> LiveMarketQuote | None: ...


class PointInTimeMarketRepository(Protocol):
    async def load_as_of(
        self, *, symbol: str, network: str, as_of: AwareDatetime
    ) -> PointInTimeMarketData: ...
