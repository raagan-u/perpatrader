import asyncio
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any, Protocol, cast

from hyperliquid.info import Info  # type: ignore[import-untyped]

from perpatrader.domain.market import (
    BookLevel,
    CandleObservation,
    FundingObservation,
    MarketEvidenceBatch,
    OrderBookObservation,
    PerpContextObservation,
)

RawObject = dict[str, Any]


class HyperliquidInfo(Protocol):
    def candles_snapshot(
        self, name: str, interval: str, startTime: int, endTime: int
    ) -> list[RawObject]: ...

    def funding_history(
        self, name: str, startTime: int, endTime: int | None = None
    ) -> list[RawObject]: ...

    def meta_and_asset_ctxs(self) -> list[Any]: ...

    def l2_snapshot(self, name: str) -> RawObject: ...


class HyperliquidMarketSource:
    """Typed, read-only boundary around Hyperliquid's synchronous official SDK."""

    def __init__(
        self,
        *,
        base_url: str,
        network: str = "MAINNET",
        timeout_seconds: float = 10.0,
        info: HyperliquidInfo | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.base_url = base_url
        self.network = network.upper()
        self.timeout_seconds = timeout_seconds
        self._info = info
        self._clock = clock or (lambda: datetime.now(UTC))

    @property
    def info(self) -> HyperliquidInfo:
        if self._info is None:
            self._info = cast(
                HyperliquidInfo,
                Info(self.base_url, skip_ws=True, timeout=self.timeout_seconds),
            )
        return self._info

    async def collect(self, symbol: str) -> MarketEvidenceBatch:
        """Called by collection; return one normalized REST evidence batch."""
        symbol = symbol.upper()
        requested_at = self._clock()
        if requested_at.tzinfo is None:
            raise ValueError("collected_at must be timezone-aware")
        requested_at = requested_at.astimezone(UTC)
        start = requested_at - timedelta(days=30)

        raw_candles = await asyncio.to_thread(
            self.info.candles_snapshot,
            symbol,
            "15m",
            _epoch_millis(start),
            _epoch_millis(requested_at),
        )
        raw_funding = await self._funding_history(symbol, start, requested_at)
        raw_meta_context = await asyncio.to_thread(self.info.meta_and_asset_ctxs)
        context_received_at = self._clock().astimezone(UTC)
        raw_book = await asyncio.to_thread(self.info.l2_snapshot, symbol)
        book_received_at = self._clock().astimezone(UTC)
        finished_at = self._clock().astimezone(UTC)

        return MarketEvidenceBatch(
            source="HYPERLIQUID",
            network=self.network,
            symbol=symbol,
            collected_at=finished_at,
            candles=tuple(
                _parse_candle(row, ingested_at=finished_at, network=self.network)
                for row in raw_candles
            ),
            funding=tuple(
                _parse_funding(row, ingested_at=finished_at, network=self.network)
                for row in raw_funding
            ),
            context=_parse_context(
                raw_meta_context,
                symbol=symbol,
                observed_at=context_received_at,
                ingested_at=finished_at,
                network=self.network,
            ),
            order_book=_parse_book(
                raw_book,
                symbol=symbol,
                received_at=book_received_at,
                ingested_at=finished_at,
                network=self.network,
            ),
        )

    async def _funding_history(
        self, symbol: str, start: datetime, end: datetime
    ) -> list[RawObject]:
        cursor = _epoch_millis(start)
        end_ms = _epoch_millis(end)
        rows_by_time: dict[int, RawObject] = {}
        while cursor <= end_ms:
            page = await asyncio.to_thread(self.info.funding_history, symbol, cursor, end_ms)
            if not page:
                break
            for row in page:
                rows_by_time[int(row["time"])] = row
            next_cursor = max(int(row["time"]) for row in page) + 1
            if next_cursor <= cursor or len(page) < 500:
                break
            cursor = next_cursor
        return [rows_by_time[key] for key in sorted(rows_by_time)]


def _parse_candle(row: RawObject, *, ingested_at: datetime, network: str) -> CandleObservation:
    open_time = _from_epoch_millis(int(row["t"]))
    close_time = _from_epoch_millis(int(row["T"]) + 1)
    is_final = close_time <= ingested_at
    available_at = close_time if is_final else ingested_at
    suffix = str(int(row["t"])) if is_final else f"{int(row['t'])}:{_epoch_millis(ingested_at)}"
    return CandleObservation(
        source_id=(f"hyperliquid:{network.lower()}:candle:{row['s']}:{row['i']}:{suffix}"),
        symbol=str(row["s"]),
        interval=str(row["i"]),
        open_time=open_time,
        close_time=close_time,
        available_at=available_at,
        ingested_at=ingested_at,
        open=Decimal(str(row["o"])),
        high=Decimal(str(row["h"])),
        low=Decimal(str(row["l"])),
        close=Decimal(str(row["c"])),
        volume=Decimal(str(row["v"])),
        trade_count=int(row["n"]),
        is_final=is_final,
    )


def _parse_funding(row: RawObject, *, ingested_at: datetime, network: str) -> FundingObservation:
    event_time = _from_epoch_millis(int(row["time"]))
    return FundingObservation(
        source_id=f"hyperliquid:{network.lower()}:funding:{row['coin']}:{row['time']}",
        symbol=str(row["coin"]),
        event_time=event_time,
        available_at=event_time,
        ingested_at=ingested_at,
        rate=Decimal(str(row["fundingRate"])),
        premium=Decimal(str(row["premium"])),
    )


def _parse_context(
    raw: list[Any],
    *,
    symbol: str,
    observed_at: datetime,
    ingested_at: datetime,
    network: str,
) -> PerpContextObservation:
    if len(raw) != 2:
        raise ValueError("Hyperliquid metaAndAssetCtxs returned an unexpected shape")
    meta, contexts = raw
    universe = meta.get("universe", [])
    index = next(
        (position for position, asset in enumerate(universe) if asset.get("name") == symbol),
        None,
    )
    if index is None or index >= len(contexts):
        raise ValueError(f"Hyperliquid does not expose perp symbol {symbol}")
    context = contexts[index]
    observed_ms = _epoch_millis(observed_at)
    return PerpContextObservation(
        source_id=f"hyperliquid:{network.lower()}:context:{symbol}:{observed_ms}",
        symbol=symbol,
        observed_at=observed_at,
        available_at=observed_at,
        ingested_at=ingested_at,
        mark_price=Decimal(str(context["markPx"])),
        oracle_price=Decimal(str(context["oraclePx"])),
        mid_price=(Decimal(str(context["midPx"])) if context.get("midPx") else None),
        funding_rate=Decimal(str(context["funding"])),
        open_interest=Decimal(str(context["openInterest"])),
        day_notional_volume=Decimal(str(context["dayNtlVlm"])),
    )


def _parse_book(
    raw: RawObject,
    *,
    symbol: str,
    received_at: datetime,
    ingested_at: datetime,
    network: str,
) -> OrderBookObservation:
    levels = raw.get("levels")
    if not isinstance(levels, list) or len(levels) != 2:
        raise ValueError("Hyperliquid l2Book returned an unexpected shape")
    venue_time = _from_epoch_millis(int(raw["time"]))
    observed_at = min(venue_time, received_at)
    return OrderBookObservation(
        source_id=(
            f"hyperliquid:{network.lower()}:book:{symbol}:{int(raw['time'])}:"
            f"{_epoch_millis(received_at)}"
        ),
        symbol=symbol,
        observed_at=observed_at,
        available_at=received_at,
        ingested_at=ingested_at,
        bids=tuple(_parse_level(level) for level in levels[0]),
        asks=tuple(_parse_level(level) for level in levels[1]),
    )


def _parse_level(raw: RawObject) -> BookLevel:
    return BookLevel(
        price=Decimal(str(raw["px"])),
        size=Decimal(str(raw["sz"])),
        order_count=int(raw["n"]),
    )


def _epoch_millis(value: datetime) -> int:
    return int(value.timestamp() * 1000)


def _from_epoch_millis(value: int) -> datetime:
    return datetime.fromtimestamp(value / 1000, tz=UTC)
