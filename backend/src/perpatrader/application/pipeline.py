import asyncio
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any, Protocol
from uuid import UUID, uuid4

from pydantic import Field

from perpatrader.application.model_provider import ModelCall, StructuredModelProvider
from perpatrader.application.runs import RunRepository
from perpatrader.domain.agents import (
    AgentArtifact,
    AgentRole,
    AnalystReport,
    DebateCase,
    PipelineDecision,
    PortfolioReview,
)
from perpatrader.domain.common import DomainModel
from perpatrader.domain.decisions import AnalysisOutcome
from perpatrader.domain.orders import OrderIntent, OrderType, Side, TimeInForce


class PipelineInputs(DomainModel):
    evidence_ids: tuple[str, ...]
    evidence: dict[str, object]
    features: dict[str, object]
    mark_price: Decimal = Field(gt=0)
    direction: AnalysisOutcome


class PipelineSnapshot(DomainModel):
    run_id: UUID
    status: str
    decision: PipelineDecision
    intent: OrderIntent | None
    portfolio_review: PortfolioReview | None
    artifacts: tuple[AgentArtifact, ...]


class PipelineStore(Protocol):
    async def load_inputs(self, run_id: UUID) -> PipelineInputs: ...

    async def persist(
        self,
        *,
        run_id: UUID,
        decision: PipelineDecision,
        intent: OrderIntent | None,
        portfolio_review: PortfolioReview | None,
        artifacts: tuple[AgentArtifact, ...],
        actor_id: str,
    ) -> PipelineSnapshot: ...

    async def fail(self, run_id: UUID, *, actor_id: str, reason: str) -> None: ...


class AgentPipelineService:
    def __init__(
        self,
        runs: RunRepository,
        store: PipelineStore,
        provider: StructuredModelProvider,
    ) -> None:
        self.runs = runs
        self.store = store
        self.provider = provider

    async def execute(self, run_id: UUID, *, actor_id: str) -> PipelineSnapshot | None:
        run = await self.runs.get(run_id)
        if run is None:
            return None
        if run.status != "EVIDENCE_READY":
            raise ValueError(f"run must be EVIDENCE_READY, got {run.status}")
        inputs = await self.store.load_inputs(run_id)
        common: dict[str, object] = {
            "symbol": run.symbol,
            "as_of": run.as_of.isoformat(),
            "evidence_ids": list(inputs.evidence_ids),
            "evidence": inputs.evidence,
            "features": inputs.features,
            "direction": inputs.direction.value,
            "trader_brief": run.trader_brief,
        }
        try:
            analyst_calls = await asyncio.gather(
                *(
                    self._analyst(role, common)
                    for role in (
                        AgentRole.MARKET_ANALYST,
                        AgentRole.DERIVATIVES_ANALYST,
                        AgentRole.SENTIMENT_ANALYST,
                    )
                )
            )
            reports = [call.output for call in analyst_calls]
            debate_payload = {
                **common,
                "analyst_reports": [r.model_dump(mode="json") for r in reports],
            }
            bull_call, bear_call = await asyncio.gather(
                self._debate(AgentRole.BULL_RESEARCHER, debate_payload),
                self._debate(AgentRole.BEAR_RESEARCHER, debate_payload),
            )
            judge_call = await self.provider.generate(
                PipelineDecision,
                stage=AgentRole.JUDGE.value,
                system_prompt=(
                    "Judge the bull and bear cases. Use only supplied evidence. "
                    "Choose LONG, SHORT, "
                    "or NO_TRADE. Missing or invalid data must never be guessed. Return the schema."
                ),
                input_payload={
                    **common,
                    "bull": bull_call.output.model_dump(mode="json"),
                    "bear": bear_call.output.model_dump(mode="json"),
                },
            )
            decision = judge_call.output
            calls: list[tuple[AgentRole, ModelCall[Any]]] = [
                *[(call.output.role, call) for call in analyst_calls],
                (AgentRole.BULL_RESEARCHER, bull_call),
                (AgentRole.BEAR_RESEARCHER, bear_call),
                (AgentRole.JUDGE, judge_call),
            ]
            intent: OrderIntent | None = None
            review: PortfolioReview | None = None
            if decision.outcome in {AnalysisOutcome.LONG, AnalysisOutcome.SHORT}:
                intent = self._build_intent(run.symbol, inputs.mark_price, decision)
                trader_call = ModelCall(
                    output=intent,
                    model="code/typed-intent-v1",
                    latency_ms=0,
                )
                pm_call = await self.provider.generate(
                    PortfolioReview,
                    stage=AgentRole.PORTFOLIO_MANAGER.value,
                    system_prompt=(
                        "Approve, resize, or reject the candidate intent. Never enlarge it."
                    ),
                    input_payload={
                        **common,
                        "decision": decision.model_dump(mode="json"),
                        "requested_notional": str(intent.notional),
                        "intent": intent.model_dump(mode="json"),
                    },
                )
                review = pm_call.output
                if review.action == "REJECT":
                    intent = None
                elif review.action == "RESIZE" and review.approved_notional is not None:
                    resized = min(intent.notional, Decimal(review.approved_notional))
                    intent = intent.model_copy(update={"notional": resized, "revision": 2})
                calls.extend(
                    [
                        (AgentRole.TRADER, trader_call),
                        (AgentRole.PORTFOLIO_MANAGER, pm_call),
                    ]
                )
            artifacts = tuple(self._artifact(role, call) for role, call in calls)
            return await self.store.persist(
                run_id=run_id,
                decision=decision,
                intent=intent,
                portfolio_review=review,
                artifacts=artifacts,
                actor_id=actor_id,
            )
        except Exception as exc:
            await self.store.fail(run_id, actor_id=actor_id, reason=type(exc).__name__)
            raise

    async def _analyst(
        self, role: AgentRole, payload: dict[str, object]
    ) -> ModelCall[AnalystReport]:
        return await self.provider.generate(
            AnalystReport,
            stage=role.value,
            system_prompt=(
                f"You are the {role.value}. Analyze only the supplied point-in-time evidence. "
                "Do no arithmetic that is already provided as a deterministic feature."
            ),
            input_payload=payload,
        )

    async def _debate(self, role: AgentRole, payload: dict[str, object]) -> ModelCall[DebateCase]:
        return await self.provider.generate(
            DebateCase,
            stage=role.value,
            system_prompt=(
                f"You are the {role.value}. Build the strongest evidence-cited case for your side "
                "and rebut the opposition without inventing facts."
            ),
            input_payload=payload,
        )

    @staticmethod
    def _build_intent(symbol: str, mark: Decimal, decision: PipelineDecision) -> OrderIntent:
        is_long = decision.outcome is AnalysisOutcome.LONG
        return OrderIntent(
            intent_id=uuid4(),
            revision=1,
            created_at=datetime.now(UTC),
            symbol=symbol,
            side=Side.BUY if is_long else Side.SELL,
            notional=Decimal("1000"),
            order_type=OrderType.LIMIT,
            limit_price=mark,
            leverage=2,
            stop_loss=mark * (Decimal("0.99") if is_long else Decimal("1.01")),
            take_profit=mark * (Decimal("1.02") if is_long else Decimal("0.98")),
            reduce_only=False,
            time_in_force=TimeInForce.GTC,
            thesis=decision.summary,
            invalidation_condition="The mark reaches the stop-loss or the evidence becomes stale.",
        )

    @staticmethod
    def _artifact(role: AgentRole, call: ModelCall[Any]) -> AgentArtifact:
        return AgentArtifact(
            role=role,
            model=call.model,
            latency_ms=call.latency_ms,
            input_tokens=call.input_tokens,
            output_tokens=call.output_tokens,
            cost_usd=call.cost_usd,
            output=call.output.model_dump(mode="json"),
        )
