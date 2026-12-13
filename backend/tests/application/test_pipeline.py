from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

import pytest

from perpatrader.application.model_provider import ModelCall
from perpatrader.application.pipeline import (
    AgentPipelineService,
    PipelineBudgetConfig,
    PipelineBudgetExceeded,
    PipelineInputs,
    PipelineSnapshot,
)
from perpatrader.application.runs import RunSnapshot
from perpatrader.domain.agents import (
    AgentArtifact,
    AgentRole,
    PipelineBudgetUsage,
    PipelineDecision,
    PortfolioReview,
    RiskReview,
)
from perpatrader.domain.decisions import AnalysisOutcome, NoDecisionReason
from perpatrader.domain.features import SizingPlan
from perpatrader.domain.orders import OrderIntent
from perpatrader.infrastructure.models import DemoStructuredProvider

AS_OF = datetime(2026, 12, 13, 8, 0, tzinfo=UTC)
EVIDENCE_IDS = ("evidence-market", "evidence-book")


class FakeRuns:
    def __init__(self, run: RunSnapshot) -> None:
        self.run = run

    async def get(self, run_id: UUID) -> RunSnapshot | None:
        return self.run if run_id == self.run.id else None


class CapturingStore:
    def __init__(self, *, available_margin: Decimal = Decimal("100000")) -> None:
        self.available_margin = available_margin
        self.failure: (
            tuple[PipelineDecision | None, NoDecisionReason | None, AgentRole, str] | None
        ) = None
        self.persisted: dict[str, Any] | None = None

    async def load_inputs(self, run_id: UUID, actor_id: str) -> PipelineInputs:
        assert actor_id == "trader"
        return PipelineInputs(
            evidence_ids=EVIDENCE_IDS,
            evidence={"PERP_CONTEXT": {"mark_price": "100000"}},
            features={"atr_volatility": {"atr": "200"}},
            mark_price=Decimal("100000"),
            hourly_funding_rate=Decimal("0.00001"),
            equity=Decimal("100000"),
            available_margin=self.available_margin,
            atr=Decimal("200"),
            direction=AnalysisOutcome.LONG,
        )

    async def persist(
        self,
        *,
        run_id: UUID,
        decision: PipelineDecision,
        intent: OrderIntent | None,
        sizing: SizingPlan | None,
        risk_reviews: tuple[RiskReview, ...],
        portfolio_review: PortfolioReview | None,
        budget: PipelineBudgetUsage,
        artifacts: tuple[AgentArtifact, ...],
        actor_id: str,
    ) -> PipelineSnapshot:
        self.persisted = {"actor_id": actor_id}
        status = "AWAITING_APPROVAL" if intent else decision.outcome.value
        return PipelineSnapshot(
            run_id=run_id,
            status=status,
            decision=decision,
            intent=intent,
            sizing=sizing,
            risk_reviews=risk_reviews,
            portfolio_review=portfolio_review,
            budget=budget,
            artifacts=artifacts,
        )

    async def fail(
        self,
        run_id: UUID,
        *,
        actor_id: str,
        decision: PipelineDecision | None,
        reason: NoDecisionReason | None,
        failure_stage: AgentRole,
        detail: str,
        budget: PipelineBudgetUsage,
        artifacts: tuple[AgentArtifact, ...],
    ) -> None:
        del run_id, actor_id, budget, artifacts
        self.failure = (decision, reason, failure_stage, detail)


class NoTradeProvider(DemoStructuredProvider):
    async def generate(
        self,
        output_type: type[Any],
        *,
        stage: str,
        system_prompt: str,
        input_payload: dict[str, object],
    ) -> ModelCall[Any]:
        if stage == "JUDGE":
            return ModelCall(
                output=PipelineDecision(
                    outcome=AnalysisOutcome.NO_TRADE,
                    confidence=70,
                    summary="Both cases are plausible but neither clears estimated trading costs.",
                    evidence_ids=EVIDENCE_IDS,
                    no_trade_reason="No cost-adjusted edge.",
                ),
                model=self.model,
                latency_ms=1,
            )
        return await super().generate(
            output_type,
            stage=stage,
            system_prompt=system_prompt,
            input_payload=input_payload,
        )


class ContextCapturingProvider(DemoStructuredProvider):
    def __init__(self) -> None:
        self.inputs: list[dict[str, object]] = []

    async def generate(
        self,
        output_type: type[Any],
        *,
        stage: str,
        system_prompt: str,
        input_payload: dict[str, object],
    ) -> ModelCall[Any]:
        self.inputs.append(input_payload)
        return await super().generate(
            output_type,
            stage=stage,
            system_prompt=system_prompt,
            input_payload=input_payload,
        )


@pytest.mark.asyncio
async def test_directional_pipeline_sizes_in_code_and_runs_opposing_risk_reviews() -> None:
    run = _run()
    store = CapturingStore()
    service = AgentPipelineService(FakeRuns(run), store, DemoStructuredProvider())

    result = await service.execute(run.id, actor_id="trader")

    assert result is not None
    assert result.status == "AWAITING_APPROVAL"
    assert result.intent is not None
    assert result.intent.notional == Decimal("4000")
    assert result.intent.revision == 2
    assert result.sizing is not None
    assert result.sizing.risk_budget == Decimal("500.000")
    assert {review.role for review in result.risk_reviews} == {
        AgentRole.RISK_ADVOCATE,
        AgentRole.RISK_SKEPTIC,
    }
    assert result.portfolio_review is not None
    assert result.portfolio_review.action == "RESIZE"
    assert result.budget.calls_used == 9
    assert [artifact.role for artifact in result.artifacts] == [
        AgentRole.MARKET_ANALYST,
        AgentRole.DERIVATIVES_ANALYST,
        AgentRole.SENTIMENT_ANALYST,
        AgentRole.BULL_RESEARCHER,
        AgentRole.BEAR_RESEARCHER,
        AgentRole.JUDGE,
        AgentRole.TRADER,
        AgentRole.RISK_ADVOCATE,
        AgentRole.RISK_SKEPTIC,
        AgentRole.PORTFOLIO_MANAGER,
    ]


@pytest.mark.asyncio
async def test_directional_pipeline_caps_notional_to_available_margin_capacity() -> None:
    run = _run()
    store = CapturingStore(available_margin=Decimal("100"))
    service = AgentPipelineService(FakeRuns(run), store, DemoStructuredProvider())

    result = await service.execute(run.id, actor_id="trader")

    assert result is not None
    assert result.sizing is not None
    assert result.sizing.equity == Decimal("100000")
    assert result.sizing.leverage == 2
    assert result.sizing.notional == Decimal("200.00")
    assert result.intent is not None
    assert result.intent.notional == Decimal("200.00")


@pytest.mark.asyncio
async def test_no_trade_exits_before_trader_risk_and_portfolio_manager() -> None:
    run = _run()
    service = AgentPipelineService(FakeRuns(run), CapturingStore(), NoTradeProvider())

    result = await service.execute(run.id, actor_id="trader")

    assert result is not None
    assert result.status == "NO_TRADE"
    assert result.intent is None
    assert result.sizing is None
    assert result.risk_reviews == ()
    assert result.portfolio_review is None
    assert result.budget.calls_used == 6
    assert result.decision.no_trade_reason == "No cost-adjusted edge."


@pytest.mark.asyncio
async def test_pipeline_compacts_repetitive_provenance_before_model_calls() -> None:
    run = _run()
    store = CapturingStore()
    provider = ContextCapturingProvider()
    original_load = store.load_inputs

    async def load_inputs(run_id: UUID, actor_id: str) -> PipelineInputs:
        inputs = await original_load(run_id, actor_id)
        return inputs.model_copy(
            update={
                "evidence": {
                    "COMPLETED_CANDLES": {
                        "count": 500,
                        "latest_close": "47954.000000000000000000",
                        "source_ids": [f"candle-{index}" for index in range(500)],
                    }
                },
                "features": {
                    "crowding_score": {
                        "score": Decimal("80.000000000000000000"),
                        "funding_rate": "0.000010979000000000",
                        "funding_source_ids": [f"funding-{index}" for index in range(500)],
                    }
                },
            }
        )

    store.load_inputs = load_inputs  # type: ignore[method-assign]
    service = AgentPipelineService(FakeRuns(run), store, provider)

    await service.execute(run.id, actor_id="trader")

    first = provider.inputs[0]
    assert first["evidence"] == {"COMPLETED_CANDLES": {"count": 500, "latest_close": "47954"}}
    assert first["features"] == {"crowding_score": {"score": "80", "funding_rate": "0.000010979"}}


@pytest.mark.asyncio
async def test_budget_exhaustion_fails_closed_with_a_typed_reason() -> None:
    run = _run()
    store = CapturingStore()
    service = AgentPipelineService(
        FakeRuns(run),
        store,
        DemoStructuredProvider(),
        PipelineBudgetConfig(maximum_calls=5),
    )

    with pytest.raises(PipelineBudgetExceeded):
        await service.execute(run.id, actor_id="trader")

    assert store.failure == (
        None,
        NoDecisionReason.ANALYSIS_BUDGET_EXHAUSTED,
        AgentRole.JUDGE,
        "PipelineBudgetExceeded",
    )


@pytest.mark.asyncio
async def test_failure_after_judge_preserves_directional_analysis_outcome() -> None:
    run = _run()
    store = CapturingStore()
    service = AgentPipelineService(
        FakeRuns(run),
        store,
        DemoStructuredProvider(),
        PipelineBudgetConfig(maximum_calls=8),
    )

    with pytest.raises(PipelineBudgetExceeded):
        await service.execute(run.id, actor_id="trader")

    assert store.failure is not None
    decision, reason, stage, detail = store.failure
    assert decision is not None
    assert decision.outcome is AnalysisOutcome.LONG
    assert reason is None
    assert stage is AgentRole.PORTFOLIO_MANAGER
    assert detail == "PipelineBudgetExceeded"


def _run() -> RunSnapshot:
    return RunSnapshot(
        id=uuid4(),
        symbol="BTC",
        as_of=AS_OF,
        execution_network="PAPER",
        analysis_network="MAINNET",
        status="EVIDENCE_READY",
        analysis_outcome=None,
        no_decision_reason=None,
        proposal_disposition="NOT_CREATED",
        trader_brief={"hunch": "Extreme funding with rising OI may be crowded."},
        config_versions={"pipeline": "agent-pipeline-v2"},
        created_by="trader",
        created_at=AS_OF,
    )
