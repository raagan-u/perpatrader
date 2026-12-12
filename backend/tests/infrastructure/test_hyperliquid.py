from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from perpatrader.infrastructure.hyperliquid import HyperliquidMarketSource


class FakeInfo:
    def __init__(self, now: datetime) -> None:
        self.now = now
        self.funding_calls: list[int] = []

    def candles_snapshot(
        self, name: str, interval: str, startTime: int, endTime: int
    ) -> list[dict[str, Any]]:
        del startTime, endTime
        final_open = self.now - timedelta(minutes=15)
        partial_open = self.now
        return [
            self._candle(name, interval, final_open, self.now),
            self._candle(name, interval, partial_open, self.now + timedelta(minutes=15)),
        ]

    def funding_history(
        self, name: str, startTime: int, endTime: int | None = None
    ) -> list[dict[str, Any]]:
        del endTime
        self.funding_calls.append(startTime)
        count = 500 if len(self.funding_calls) == 1 else 1
        return [
            {
                "coin": name,
                "fundingRate": "0.00001",
                "premium": "0.00002",
                "time": startTime + index * 3_600_000,
            }
            for index in range(count)
        ]

    def meta_and_asset_ctxs(self) -> list[Any]:
        return [
            {"universe": [{"name": "BTC", "szDecimals": 5, "maxLeverage": 40}]},
            [
                {
                    "dayNtlVlm": "123456789.12",
                    "funding": "0.00001",
                    "markPx": "100001.0",
                    "midPx": "100000.5",
                    "openInterest": "25000.25",
                    "oraclePx": "99999.0",
                    "premium": "0.00002",
                    "prevDayPx": "99000.0",
                }
            ],
        ]

    def l2_snapshot(self, name: str) -> dict[str, Any]:
        return {
            "coin": name,
            "time": int(self.now.timestamp() * 1000),
            "levels": [
                [{"px": "100000", "sz": "1.5", "n": 2}],
                [{"px": "100001", "sz": "1.25", "n": 3}],
            ],
        }

    @staticmethod
    def _candle(
        symbol: str, interval: str, open_time: datetime, close_time: datetime
    ) -> dict[str, Any]:
        return {
            "T": int(close_time.timestamp() * 1000) - 1,
            "c": "100000",
            "h": "100100",
            "i": interval,
            "l": "99800",
            "n": 42,
            "o": "99900",
            "s": symbol,
            "t": int(open_time.timestamp() * 1000),
            "v": "12.5",
        }


@pytest.mark.asyncio
async def test_collect_normalizes_live_and_historical_market_evidence() -> None:
    now = datetime(2026, 12, 11, 12, 0, tzinfo=UTC)
    info = FakeInfo(now)
    source = HyperliquidMarketSource(
        base_url="https://example.invalid",
        info=info,
        clock=lambda: now,
    )

    batch = await source.collect("btc")

    assert batch.symbol == "BTC"
    assert len(batch.completed_candles) == 1
    assert batch.forming_candle is not None
    assert batch.forming_candle.available_at == now
    assert len(batch.funding) == 501
    assert len(info.funding_calls) == 2
    assert batch.context.mark_price.as_tuple().exponent == -1
    assert batch.context.open_interest.as_tuple().exponent == -2
    assert batch.order_book.bids[0].price < batch.order_book.asks[0].price


@pytest.mark.asyncio
async def test_collect_rejects_unknown_perp_symbol() -> None:
    now = datetime(2026, 12, 11, 12, 0, tzinfo=UTC)
    source = HyperliquidMarketSource(
        base_url="https://example.invalid",
        info=FakeInfo(now),
        clock=lambda: now,
    )

    with pytest.raises(ValueError, match="does not expose perp symbol ETH"):
        await source.collect("ETH")
