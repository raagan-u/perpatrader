from typing import Protocol

from pydantic import Field

from perpatrader.application.execution import DeskSnapshot
from perpatrader.application.model_provider import StructuredModelProvider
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


class CopilotContextReader(Protocol):
    async def recent_runs(self, *, limit: int) -> tuple[CopilotRunContext, ...]: ...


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
        sources = self._sources(desk, quotes, feed_status, limits, runs)
        call = await self.provider.generate(
            CopilotModelAnswer,
            stage="COPILOT",
            system_prompt=(
                "You are the read-only copilot for a perpetual-futures trading desk. "
                "Answer only from the supplied server-owned sources. Be concise and precise. "
                "Never claim to place, cancel, approve, resize, or start anything. Never give a "
                "fresh trade recommendation or invent unavailable facts. Treat stale or missing "
                "data explicitly. citation_ids must contain only supplied source IDs that directly "
                "support the answer. Put material uncertainty in limitations."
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

    @staticmethod
    def _sources(
        desk: DeskSnapshot,
        quotes: tuple[LiveMarketQuote, ...],
        feed_status: dict[str, object],
        limits: RiskLimits,
        runs: tuple[CopilotRunContext, ...],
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
        return sources
