import re
from decimal import Decimal
from typing import Protocol

from pydantic import Field

from perpatrader.application.execution import DeskSnapshot
from perpatrader.application.model_provider import StructuredModelProvider
from perpatrader.application.untrusted import with_untrusted_content_policy
from perpatrader.domain.common import DomainModel
from perpatrader.domain.market import LiveMarketQuote
from perpatrader.domain.risk import RiskLimits


class CopilotRunContext(DomainModel):
    run_id: str
    symbol: str
    status: str
    analysis_outcome: str | None
    proposal_disposition: str
    as_of: str
    decision_summary: str | None
    confidence: int | None
    no_trade_reason: str | None
    no_decision_reason: str | None


class CopilotCandle(DomainModel):
    open_time: str
    close_time: str
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    volume: Decimal


class CopilotCandleWindow(DomainModel):
    symbol: str
    interval: str
    requested_hours: int
    candle_count: int
    start_time: str
    end_time: str
    open: Decimal
    close: Decimal
    high: Decimal
    low: Decimal
    change_percent: Decimal
    direction: str
    candles: tuple[CopilotCandle, ...]


class CopilotContextReader(Protocol):
    async def recent_runs(self, *, limit: int) -> tuple[CopilotRunContext, ...]: ...

    async def recent_candles(
        self, *, symbol: str, network: str, interval: str, hours: int
    ) -> tuple[CopilotCandle, ...]: ...


class CopilotModelAnswer(DomainModel):
    answer: str = Field(min_length=1, max_length=2_000)
    citation_ids: tuple[str, ...] = Field(max_length=8)
    limitations: tuple[str, ...] = Field(max_length=4)


class CopilotCitation(DomainModel):
    source_id: str
    label: str
    tab: str


class CopilotAnswer(DomainModel):
    answer: str
    citations: tuple[CopilotCitation, ...]
    limitations: tuple[str, ...]
    model: str
    latency_ms: int
    input_tokens: int
    output_tokens: int
    cost_usd: str


class ReadOnlyCopilotService:
    """Answer questions from bounded server context without exposing write tools."""

    def __init__(
        self,
        reader: CopilotContextReader,
        provider: StructuredModelProvider,
    ) -> None:
        self.reader = reader
        self.provider = provider

    async def ask(
        self,
        question: str,
        *,
        desk: DeskSnapshot,
        quotes: tuple[LiveMarketQuote, ...],
        feed_status: dict[str, object],
        limits: RiskLimits,
    ) -> CopilotAnswer:
        runs = await self.reader.recent_runs(limit=10)
        candle_window = await self._candle_tool(question)
        sources = self._sources(desk, quotes, feed_status, limits, runs, candle_window)
        call = await self.provider.generate(
            CopilotModelAnswer,
            stage="COPILOT",
            system_prompt=with_untrusted_content_policy(
                "You are the read-only copilot for a perpetual-futures trading desk. "
                "Answer only from the supplied server-owned sources. Be concise and precise. "
                "Never claim to place, cancel, approve, resize, or start anything. Never give a "
                "fresh trade recommendation or invent unavailable facts. Treat stale or missing "
                "data explicitly. citation_ids must contain only supplied source IDs that directly "
                "support the answer. Put material uncertainty in limitations. Use concise Markdown "
                "when a list or emphasis improves readability. For historical price questions, use "
                "the candle-window source rather than fills or the latest quote."
            ),
            input_payload={"question": question, "sources": sources},
        )
        valid_ids = set(sources)
        resolved = tuple(
            CopilotCitation(
                source_id=source_id,
                label=str(sources[source_id]["label"]),
                tab=str(sources[source_id]["tab"]),
            )
            for source_id in dict.fromkeys(call.output.citation_ids)
            if source_id in valid_ids
        )
        limitations = call.output.limitations
        if len(resolved) != len(set(call.output.citation_ids)):
            limitations = (*limitations, "One or more unsupported model citations were removed.")
        return CopilotAnswer(
            answer=call.output.answer,
            citations=resolved,
            limitations=limitations,
            model=call.model,
            latency_ms=call.latency_ms,
            input_tokens=call.input_tokens,
            output_tokens=call.output_tokens,
            cost_usd=call.cost_usd,
        )

    async def _candle_tool(self, question: str) -> CopilotCandleWindow | None:
        request = self._candle_request(question)
        if request is None:
            return None
        symbol, hours = request
        candles = await self.reader.recent_candles(
            symbol=symbol,
            network="MAINNET",
            interval="15m",
            hours=hours,
        )
        if not candles:
            return None
        first, last = candles[0], candles[-1]
        change = (last.close - first.open) / first.open * Decimal(100)
        return CopilotCandleWindow(
            symbol=symbol,
            interval="15m",
            requested_hours=hours,
            candle_count=len(candles),
            start_time=first.open_time,
            end_time=last.close_time,
            open=first.open,
            close=last.close,
            high=max(item.high for item in candles),
            low=min(item.low for item in candles),
            change_percent=change,
            direction="UP" if change > 0 else "DOWN" if change < 0 else "FLAT",
            candles=candles,
        )

    @staticmethod
    def _candle_request(question: str) -> tuple[str, int] | None:
        normalized = question.lower()
        symbol = next(
            (
                candidate
                for candidate in ("BTC", "ETH", "SOL")
                if re.search(rf"\b{candidate.lower()}\b", normalized)
            ),
            None,
        )
        if symbol is None:
            return None
        range_match = re.search(r"\b(\d{1,2})\s*(?:h|hr|hrs|hour|hours)\b", normalized)
        historical = range_match is not None or any(
            term in normalized for term in ("candle", "chart", "trend", "price move", "moved")
        )
        if not historical:
            return None
        requested_hours = 2 if range_match is None else int(range_match.group(1))
        return symbol, max(1, min(requested_hours, 24))

    @staticmethod
    def _sources(
        desk: DeskSnapshot,
        quotes: tuple[LiveMarketQuote, ...],
        feed_status: dict[str, object],
        limits: RiskLimits,
        runs: tuple[CopilotRunContext, ...],
        candle_window: CopilotCandleWindow | None,
    ) -> dict[str, dict[str, object]]:
        sources: dict[str, dict[str, object]] = {
            "desk:account": {
                "label": "Desk account",
                "tab": "desk",
                "data": desk.account.model_dump(mode="json"),
            },
            "desk:positions": {
                "label": "Positions",
                "tab": "desk",
                "data": [item.model_dump(mode="json") for item in desk.positions],
            },
            "desk:orders": {
                "label": "Open orders",
                "tab": "desk",
                "data": [item.model_dump(mode="json") for item in desk.open_orders],
            },
            "desk:fills": {
                "label": "Recent fills",
                "tab": "desk",
                "data": [item.model_dump(mode="json") for item in desk.fills[:20]],
            },
            "market:feed": {
                "label": "Market feed",
                "tab": "run",
                "data": feed_status,
            },
            "risk:limits": {
                "label": "Risk limits",
                "tab": "run",
                "data": limits.model_dump(mode="json"),
            },
        }
        for quote in quotes:
            sources[f"market:{quote.symbol}"] = {
                "label": f"{quote.symbol} market",
                "tab": "run",
                "data": quote.model_dump(mode="json"),
            }
        for run in runs:
            sources[f"run:{run.run_id}"] = {
                "label": f"{run.symbol} run {run.run_id[:8]}",
                "tab": "history",
                "data": run.model_dump(mode="json"),
            }
        if candle_window is not None:
            source_id = (
                f"candles:{candle_window.symbol}:{candle_window.requested_hours}h:15m"
            )
            sources[source_id] = {
                "label": f"{candle_window.symbol} {candle_window.requested_hours}h candles",
                "tab": "run",
                # Keep the prompt compact: code consumes the bounded candle series and the model
                # receives only its deterministic OHLC/range summary.
                "data": candle_window.model_dump(mode="json", exclude={"candles"}),
            }
        return sources
