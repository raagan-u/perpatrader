import asyncio
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import httpx

from perpatrader.domain.market import (
    FearGreedObservation,
    GlobalSentimentObservation,
    SentimentEvidenceBatch,
)


class CoinMarketCapSentimentSource:
    """Load public CMC sentiment context without requiring a commercial API key."""

    def __init__(
        self,
        *,
        base_url: str,
        timeout_seconds: float,
        clock: Callable[[], datetime] | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout_seconds = timeout_seconds
        self.clock = clock or (lambda: datetime.now(UTC))
        self.transport = transport

    async def collect(self) -> SentimentEvidenceBatch:
        """Fetch Fear & Greed history and global metrics concurrently."""
        collected_at = self.clock()
        async with httpx.AsyncClient(
            timeout=self.timeout_seconds,
            transport=self.transport,
        ) as client:
            fear_response, global_response = await asyncio.gather(
                client.get(
                    f"{self.base_url}/v3/fear-and-greed/historical",
                    params={"limit": 8},
                ),
                client.get(f"{self.base_url}/v1/global-metrics/quotes/latest"),
            )
        fear_response.raise_for_status()
        global_response.raise_for_status()
        return SentimentEvidenceBatch(
            source="COINMARKETCAP",
            collected_at=collected_at,
            fear_greed=self._fear_greed(fear_response.json(), collected_at),
            global_metrics=self._global_metrics(global_response.json(), collected_at),
        )

    def _fear_greed(
        self, payload: object, collected_at: datetime
    ) -> tuple[FearGreedObservation, ...]:
        root = self._mapping(payload, "Fear & Greed response")
        raw_items = root.get("data")
        if not isinstance(raw_items, list):
            raise ValueError("CoinMarketCap Fear & Greed response has no data list")
        observations: list[FearGreedObservation] = []
        for raw in raw_items:
            item = self._mapping(raw, "Fear & Greed observation")
            observed_at = self._timestamp(item.get("timestamp"))
            observations.append(
                FearGreedObservation(
                    source_id=f"cmc:fear-greed:{observed_at.isoformat()}",
                    observed_at=observed_at,
                    # CMC does not expose a publication timestamp. First-seen time is
                    # conservative and prevents historical runs from seeing future fetches.
                    available_at=collected_at,
                    ingested_at=collected_at,
                    value=int(item["value"]),
                    classification=str(item.get("value_classification", "UNKNOWN")),
                )
            )
        return tuple(observations)

    def _global_metrics(
        self, payload: object, collected_at: datetime
    ) -> GlobalSentimentObservation:
        root = self._mapping(payload, "global metrics response")
        data = self._mapping(root.get("data"), "global metrics data")
        observed_at = self._timestamp(data.get("last_updated"))
        raw_quote = data.get("quote")
        usd_quote = raw_quote.get("USD") if isinstance(raw_quote, Mapping) else None
        quote = self._mapping(usd_quote, "global metrics USD quote")
        return GlobalSentimentObservation(
            source_id=f"cmc:global-metrics:{observed_at.isoformat()}",
            observed_at=observed_at,
            available_at=collected_at,
            ingested_at=collected_at,
            btc_dominance=Decimal(str(data["btc_dominance"])),
            btc_dominance_change_24h=self._optional_decimal(
                data.get("btc_dominance_24h_percentage_change")
            ),
            total_market_cap_usd=self._optional_decimal(quote.get("total_market_cap")),
        )

    @staticmethod
    def _mapping(value: object, label: str) -> Mapping[str, Any]:
        if not isinstance(value, Mapping):
            raise ValueError(f"CoinMarketCap {label} is malformed")
        return value

    @staticmethod
    def _optional_decimal(value: object) -> Decimal | None:
        return None if value is None else Decimal(str(value))

    @staticmethod
    def _timestamp(value: object) -> datetime:
        if isinstance(value, int | float):
            return datetime.fromtimestamp(value, UTC)
        if isinstance(value, str):
            if value.isdigit():
                return datetime.fromtimestamp(int(value), UTC)
            return datetime.fromisoformat(value.replace("Z", "+00:00"))
        raise ValueError("CoinMarketCap timestamp is missing")
