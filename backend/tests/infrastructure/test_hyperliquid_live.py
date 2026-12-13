import asyncio
from collections.abc import Callable
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import pytest

from perpatrader.domain.market import LiveFeedState, LiveMarketUpdate
from perpatrader.infrastructure.hyperliquid_live import (
    HyperliquidLiveMarketFeed,
    parse_live_message,
)

RECEIVED_AT = datetime(2026, 12, 13, 12, 0, tzinfo=UTC)


def test_parse_active_asset_context() -> None:
    update = parse_live_message(_context_message(), received_at=RECEIVED_AT)

    assert update is not None
    assert update.symbol == "BTC"
    assert update.context is not None
    assert update.context.mark_price == Decimal("90123.5")
    assert update.context.funding_rate == Decimal("0.000012")
    assert update.context.open_interest == Decimal("14500.25")
    assert update.context.available_at == RECEIVED_AT


def test_parse_order_book_and_forming_candle() -> None:
    book = parse_live_message(
        {
            "channel": "l2Book",
            "data": {
                "coin": "BTC",
                "time": int(RECEIVED_AT.timestamp() * 1_000),
                "levels": [
                    [{"px": "90123", "sz": "1.2", "n": 3}],
                    [{"px": "90124", "sz": "0.8", "n": 2}],
                ],
            },
        },
        received_at=RECEIVED_AT,
    )
    candle = parse_live_message(
        {
            "channel": "candle",
            "data": {
                "t": int(RECEIVED_AT.timestamp() * 1_000),
                "T": int(RECEIVED_AT.timestamp() * 1_000) + 899_999,
                "s": "BTC",
                "i": "15m",
                "o": "90100",
                "c": "90123.5",
                "h": "90200",
                "l": "90000",
                "v": "42.5",
                "n": 84,
            },
        },
        received_at=RECEIVED_AT,
    )

    assert book is not None and book.order_book is not None
    assert book.order_book.bids[0].price == Decimal("90123")
    assert book.order_book.asks[0].price == Decimal("90124")
    assert candle is not None and candle.candle is not None
    assert candle.candle.is_final is False
    assert candle.candle.available_at == RECEIVED_AT


@pytest.mark.asyncio
async def test_feed_reconnects_resubscribes_and_persists() -> None:
    first = FakeClient(alive=False)
    second = FakeClient(alive=True, emit_on_context=True)
    clients = iter((first, second))
    updates: list[LiveMarketUpdate] = []

    async def persist(update: LiveMarketUpdate) -> None:
        updates.append(update)
        feed.stop()

    feed = HyperliquidLiveMarketFeed(
        base_url="https://api.hyperliquid.xyz",
        timeout_seconds=1,
        symbols=("BTC", "ETH", "SOL"),
        persist=persist,
        stale_after_seconds=5,
        initial_backoff_seconds=0.01,
        maximum_backoff_seconds=0.01,
        client_factory=lambda: next(clients),
    )

    await asyncio.wait_for(feed.run(), timeout=1)

    assert len(first.subscriptions) == 9
    assert len(second.subscriptions) == 9
    assert first.closed is True
    assert second.closed is True
    assert [update.symbol for update in updates] == ["BTC"]
    assert feed.status().reconnect_count == 1
    assert feed.status().state is LiveFeedState.STOPPED


class FakeClient:
    def __init__(self, *, alive: bool, emit_on_context: bool = False) -> None:
        self.alive = alive
        self.emit_on_context = emit_on_context
        self.subscriptions: list[dict[str, Any]] = []
        self.closed = False

    def subscribe(
        self,
        subscription: dict[str, Any],
        callback: Callable[[dict[str, Any]], None],
    ) -> int:
        self.subscriptions.append(subscription)
        if (
            self.emit_on_context
            and subscription["type"] == "activeAssetCtx"
            and subscription["coin"] == "BTC"
        ):
            callback(_context_message())
            self.emit_on_context = False
        return len(self.subscriptions)

    def is_alive(self) -> bool:
        return self.alive

    def close(self) -> None:
        self.closed = True


def _context_message() -> dict[str, Any]:
    return {
        "channel": "activeAssetCtx",
        "data": {
            "coin": "BTC",
            "ctx": {
                "markPx": "90123.5",
                "oraclePx": "90120",
                "midPx": "90123.25",
                "funding": "0.000012",
                "openInterest": "14500.25",
                "dayNtlVlm": "5820000000",
            },
        },
    }
