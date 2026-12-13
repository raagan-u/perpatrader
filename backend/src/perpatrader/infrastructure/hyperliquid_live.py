import asyncio
import logging
from collections.abc import Awaitable, Callable
from contextlib import suppress
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any, Protocol, cast

from hyperliquid.info import Info  # type: ignore[import-untyped]

from perpatrader.domain.market import (
    LiveFeedState,
    LiveFeedStatus,
    LiveMarketUpdate,
    PerpContextObservation,
)
from perpatrader.infrastructure.hyperliquid import _parse_book, _parse_candle
from perpatrader.observability import log_event

logger = logging.getLogger(__name__)
RawMessage = dict[str, Any]


class LiveMarketClient(Protocol):
    def subscribe(
        self, subscription: dict[str, Any], callback: Callable[[RawMessage], None]
    ) -> int: ...

    def is_alive(self) -> bool: ...

    def close(self) -> None: ...


class SdkLiveMarketClient:
    def __init__(self, *, base_url: str, timeout_seconds: float) -> None:
        self.info = Info(base_url, skip_ws=False, timeout=timeout_seconds)

    def subscribe(
        self, subscription: dict[str, Any], callback: Callable[[RawMessage], None]
    ) -> int:
        return int(self.info.subscribe(cast(Any, subscription), callback))

    def is_alive(self) -> bool:
        return self.info.ws_manager is not None and self.info.ws_manager.is_alive()

    def close(self) -> None:
        if self.info.ws_manager is not None:
            self.info.disconnect_websocket()


class HyperliquidLiveMarketFeed:
    """Maintain one resilient public stream and hand updates to persistence."""

    CHANNELS = ("activeAssetCtx", "l2Book", "candle")

    def __init__(
        self,
        *,
        base_url: str,
        timeout_seconds: float,
        symbols: tuple[str, ...],
        persist: Callable[[LiveMarketUpdate], Awaitable[None]],
        stale_after_seconds: float = 15,
        queue_size: int = 2_000,
        initial_backoff_seconds: float = 1,
        maximum_backoff_seconds: float = 30,
        client_factory: Callable[[], LiveMarketClient] | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.base_url = base_url
        self.timeout_seconds = timeout_seconds
        self.symbols = symbols
        self.persist = persist
        self.stale_after_seconds = stale_after_seconds
        self.queue_size = queue_size
        self.initial_backoff_seconds = initial_backoff_seconds
        self.maximum_backoff_seconds = maximum_backoff_seconds
        self.client_factory = client_factory or self._sdk_client
        self.clock = clock or (lambda: datetime.now(UTC))
        self._stop = asyncio.Event()
        self._state = LiveFeedState.CONNECTING
        self._started_at = self.clock()
        self._last_message_at: datetime | None = None
        self._last_by_symbol: dict[str, datetime | None] = dict.fromkeys(symbols)
        self._reconnect_count = 0
        self._dropped_messages = 0
        self._last_error: str | None = None
        self._connection_had_message = False

    def _sdk_client(self) -> LiveMarketClient:
        return SdkLiveMarketClient(
            base_url=self.base_url,
            timeout_seconds=self.timeout_seconds,
        )

    def stop(self) -> None:
        self._stop.set()

    def status(self) -> LiveFeedStatus:
        """Return the health snapshot exposed by the market-status route."""
        return LiveFeedStatus(
            state=self._state,
            symbols=self.symbols,
            channels=self.CHANNELS,
            started_at=self._started_at,
            last_message_at=self._last_message_at,
            last_message_by_symbol=self._last_by_symbol,
            reconnect_count=self._reconnect_count,
            dropped_messages=self._dropped_messages,
            stale_after_seconds=Decimal(str(self.stale_after_seconds)),
            last_error=self._last_error,
        )

    async def run(self) -> None:
        """Started by FastAPI lifespan; reconnect until the process requests stop."""
        backoff = self.initial_backoff_seconds
        while not self._stop.is_set():
            client: LiveMarketClient | None = None
            try:
                self._state = (
                    LiveFeedState.CONNECTING
                    if self._reconnect_count == 0
                    else LiveFeedState.RECONNECTING
                )
                client = await asyncio.to_thread(self.client_factory)
                self._connection_had_message = False
                await self._consume(client)
                backoff = self.initial_backoff_seconds
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                if self._connection_had_message:
                    backoff = self.initial_backoff_seconds
                self._reconnect_count += 1
                self._last_error = type(exc).__name__
                self._state = LiveFeedState.RECONNECTING
                log_event(
                    logger,
                    "market_websocket_reconnecting",
                    level=logging.WARNING,
                    reconnect_count=self._reconnect_count,
                    error_type=type(exc).__name__,
                    backoff_seconds=backoff,
                )
            finally:
                if client is not None:
                    try:
                        await asyncio.to_thread(client.close)
                    except Exception as exc:
                        log_event(
                            logger,
                            "market_websocket_close_failed",
                            level=logging.WARNING,
                            error_type=type(exc).__name__,
                        )
            if not self._stop.is_set():
                with suppress(TimeoutError):
                    await asyncio.wait_for(self._stop.wait(), timeout=backoff)
                backoff = min(backoff * 2, self.maximum_backoff_seconds)
        self._state = LiveFeedState.STOPPED
        log_event(logger, "market_websocket_stopped")

    async def _consume(self, client: LiveMarketClient) -> None:
        loop = asyncio.get_running_loop()
        queue: asyncio.Queue[tuple[RawMessage, datetime]] = asyncio.Queue(self.queue_size)

        def callback(message: RawMessage) -> None:
            received_at = self.clock()
            loop.call_soon_threadsafe(self._enqueue, queue, message, received_at)

        for symbol in self.symbols:
            client.subscribe({"type": "activeAssetCtx", "coin": symbol}, callback)
            client.subscribe({"type": "l2Book", "coin": symbol}, callback)
            client.subscribe(
                {"type": "candle", "coin": symbol, "interval": "15m"},
                callback,
            )
        log_event(
            logger,
            "market_websocket_subscribed",
            symbols=list(self.symbols),
            subscription_count=len(self.symbols) * len(self.CHANNELS),
        )
        connected_at = self.clock()
        connection_last_message_at = connected_at
        while not self._stop.is_set():
            if not client.is_alive() and queue.empty():
                raise ConnectionError("Hyperliquid WebSocket disconnected")
            try:
                message, received_at = await asyncio.wait_for(queue.get(), timeout=1)
            except TimeoutError:
                if (
                    self.clock() - connection_last_message_at
                ).total_seconds() > self.stale_after_seconds:
                    self._state = LiveFeedState.STALE
                    raise TimeoutError("Hyperliquid WebSocket feed became stale") from None
                continue
            update = parse_live_message(message, received_at=received_at)
            if update is None:
                continue
            await self.persist(update)
            self._connection_had_message = True
            first_live_message = self._state is not LiveFeedState.LIVE
            self._state = LiveFeedState.LIVE
            self._last_error = None
            self._last_message_at = received_at
            connection_last_message_at = received_at
            self._last_by_symbol[update.symbol] = received_at
            if first_live_message:
                log_event(
                    logger,
                    "market_websocket_live",
                    symbol=update.symbol,
                    channel=update.channel,
                    reconnect_count=self._reconnect_count,
                )

    def _enqueue(
        self,
        queue: asyncio.Queue[tuple[RawMessage, datetime]],
        message: RawMessage,
        received_at: datetime,
    ) -> None:
        try:
            queue.put_nowait((message, received_at))
        except asyncio.QueueFull:
            self._dropped_messages += 1
            if self._dropped_messages == 1 or self._dropped_messages % 100 == 0:
                log_event(
                    logger,
                    "market_websocket_message_dropped",
                    level=logging.ERROR,
                    dropped_messages=self._dropped_messages,
                )


def parse_live_message(
    message: RawMessage,
    *,
    received_at: datetime,
    network: str = "MAINNET",
) -> LiveMarketUpdate | None:
    """Convert an SDK callback into one typed observation or ignore it."""
    channel = str(message.get("channel", ""))
    data = message.get("data")
    if not isinstance(data, dict):
        return None
    if channel == "activeAssetCtx":
        symbol = str(data["coin"])
        context = data["ctx"]
        if not isinstance(context, dict):
            raise ValueError("activeAssetCtx has no context")
        stamp = int(received_at.timestamp() * 1_000_000)
        return LiveMarketUpdate(
            network=network,
            channel=channel,
            context=PerpContextObservation(
                source_id=f"hyperliquid:{network.lower()}:live-context:{symbol}:{stamp}",
                symbol=symbol,
                observed_at=received_at,
                available_at=received_at,
                ingested_at=received_at,
                mark_price=Decimal(str(context["markPx"])),
                oracle_price=Decimal(str(context["oraclePx"])),
                mid_price=(
                    Decimal(str(context["midPx"])) if context.get("midPx") is not None else None
                ),
                funding_rate=Decimal(str(context["funding"])),
                open_interest=Decimal(str(context["openInterest"])),
                day_notional_volume=Decimal(str(context["dayNtlVlm"])),
            ),
        )
    if channel == "l2Book":
        symbol = str(data["coin"])
        return LiveMarketUpdate(
            network=network,
            channel=channel,
            order_book=_parse_book(
                data,
                symbol=symbol,
                received_at=received_at,
                ingested_at=received_at,
                network=network,
            ),
        )
    if channel == "candle":
        return LiveMarketUpdate(
            network=network,
            channel=channel,
            candle=_parse_candle(data, ingested_at=received_at, network=network),
        )
    return None
