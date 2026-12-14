from datetime import UTC, datetime
from decimal import Decimal
from typing import Annotated, cast

from fastapi import APIRouter, Depends, HTTPException, Path, Request, status
from pydantic import AwareDatetime

from perpatrader.api.auth import Capability, Principal, require_capability
from perpatrader.api.dependencies import get_live_market_reader, get_market_evidence_service
from perpatrader.application.market_data import CollectMarketEvidenceService
from perpatrader.domain.common import DomainModel
from perpatrader.domain.market import (
    LiveFeedState,
    LiveFeedStatus,
    LiveMarketQuote,
    LiveMarketReader,
)

router = APIRouter(prefix="/api/v1/market", tags=["market-data"])


class MarketCollectionResponse(DomainModel):
    source: str
    network: str
    symbol: str
    collected_at: AwareDatetime
    completed_candles: int
    has_forming_candle: bool
    funding_observations: int
    mark_price: Decimal
    oracle_price: Decimal
    funding_rate: Decimal
    open_interest: Decimal
    best_bid: Decimal | None
    best_ask: Decimal | None
    sentiment_available: bool
    fear_greed_value: int | None
    btc_dominance: Decimal | None


MarketServiceDependency = Annotated[
    CollectMarketEvidenceService, Depends(get_market_evidence_service)
]
CollectPrincipal = Annotated[Principal, Depends(require_capability(Capability.RUNS_CREATE))]
ReadPrincipal = Annotated[Principal, Depends(require_capability(Capability.RUNS_READ))]
LiveMarketReaderDependency = Annotated[LiveMarketReader, Depends(get_live_market_reader)]


@router.get("/live/status", response_model=LiveFeedStatus)
async def live_market_status(
    request: Request,
    _principal: ReadPrincipal,
) -> LiveFeedStatus:
    """Return in-process WebSocket health for the authenticated app shell."""
    feed = request.app.state.live_market_feed
    if feed is not None:
        return cast(LiveFeedStatus, feed.status())
    now = datetime.now(UTC)
    return LiveFeedStatus(
        state=LiveFeedState.DISABLED,
        symbols=("BTC", "ETH", "SOL"),
        channels=("activeAssetCtx", "l2Book", "candle"),
        started_at=now,
        last_message_at=None,
        last_message_by_symbol={"BTC": None, "ETH": None, "SOL": None},
        reconnect_count=0,
        dropped_messages=0,
        stale_after_seconds=Decimal(str(request.app.state.settings.market_live_stale_seconds)),
        last_error=None,
    )


@router.get("/{symbol}/quote", response_model=LiveMarketQuote)
async def latest_market_quote(
    symbol: Annotated[str, Path(pattern=r"^(BTC|ETH|SOL)$")],
    _principal: ReadPrincipal,
    reader: LiveMarketReaderDependency,
) -> LiveMarketQuote:
    """Return the newest persisted context polled by the visible Run screen."""
    quote = await reader.latest_quote(symbol=symbol, network="MAINNET")
    if quote is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Live quote unavailable")
    return quote


@router.post(
    "/{symbol}/collect",
    response_model=MarketCollectionResponse,
    status_code=status.HTTP_201_CREATED,
)
async def collect_market_evidence(
    symbol: Annotated[str, Path(pattern=r"^(BTC|ETH|SOL)$")],
    _principal: CollectPrincipal,
    service: MarketServiceDependency,
) -> MarketCollectionResponse:
    """Backfill and persist evidence before the frontend creates a run clock."""
    batch = await service.collect(symbol)
    best_bid = batch.order_book.bids[0].price if batch.order_book.bids else None
    best_ask = batch.order_book.asks[0].price if batch.order_book.asks else None
    sentiment = batch.sentiment
    fear_greed_value = (
        sentiment.fear_greed[0].value if sentiment is not None and sentiment.fear_greed else None
    )
    btc_dominance = (
        sentiment.global_metrics.btc_dominance
        if sentiment is not None and sentiment.global_metrics is not None
        else None
    )
    return MarketCollectionResponse(
        source=batch.source,
        network=batch.network,
        symbol=batch.symbol,
        collected_at=batch.collected_at,
        completed_candles=len(batch.completed_candles),
        has_forming_candle=batch.forming_candle is not None,
        funding_observations=len(batch.funding),
        mark_price=batch.context.mark_price,
        oracle_price=batch.context.oracle_price,
        funding_rate=batch.context.funding_rate,
        open_interest=batch.context.open_interest,
        best_bid=best_bid,
        best_ask=best_ask,
        sentiment_available=sentiment is not None,
        fear_greed_value=fear_greed_value,
        btc_dominance=btc_dominance,
    )
