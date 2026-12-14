import asyncio
import logging
import re
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from typing import Any, Protocol, TypeVar
from uuid import UUID, uuid4

from pydantic import BaseModel, Field, ValidationError

from perpatrader.application.alerts import Alerter, AlertKind, notify
from perpatrader.application.model_provider import (
    ModelCall,
    ModelProviderRequestError,
    StructuredModelProvider,
)
from perpatrader.application.runs import RunRepository
from perpatrader.application.untrusted import with_untrusted_content_policy
from perpatrader.domain.agents import (
    AgentArtifact,
    AgentRole,
    AnalystReport,
    DebateCase,
    PipelineBudgetUsage,
    PipelineDecision,
    PortfolioReview,
    RiskReview,
)
from perpatrader.domain.common import DomainModel
from perpatrader.domain.decisions import AnalysisOutcome, NoDecisionReason
from perpatrader.domain.features import SizingConfig, SizingPlan, calculate_sizing_plan
from perpatrader.domain.orders import OrderIntent, OrderType, Side, TimeInForce
from perpatrader.observability import log_event

OutputT = TypeVar("OutputT", bound=BaseModel)
logger = logging.getLogger(__name__)
LONG_DECIMAL = re.compile(r"^-?\d+\.\d{7,}$")


def _compact_model_context(value: object) -> object:
    """Remove repetitive provenance arrays while preserving persisted audit evidence."""
    if isinstance(value, list | tuple):
        return [_compact_model_context(item) for item in value]
    if isinstance(value, Decimal):
        return _plain_decimal(value)
    if isinstance(value, str) and LONG_DECIMAL.fullmatch(value):
        return _plain_decimal(Decimal(value))
    if not isinstance(value, dict):
        return value
    return {
        key: _compact_model_context(item)
        for key, item in value.items()
        if key not in {"source_ids", "funding_source_ids"}
    }


def _plain_decimal(value: Decimal) -> str:
    rendered = format(value, "f")
    if "." in rendered:
        rendered = rendered.rstrip("0").rstrip(".")
    return rendered or "0"


class PipelineBudgetConfig(DomainModel):
    maximum_calls: int = Field(default=10, ge=1, le=30)
    maximum_tokens: int = Field(default=100_000, ge=1)
    maximum_cost_usd: Decimal = Field(default=Decimal("1.00"), ge=0)


class PipelineInputs(DomainModel):
    evidence_ids: tuple[str, ...]
    evidence: dict[str, object]
    features: dict[str, object]
    mark_price: Decimal = Field(gt=0)
    hourly_funding_rate: Decimal
    equity: Decimal = Field(gt=0)
    available_margin: Decimal = Field(gt=0)
    atr: Decimal | None = Field(default=None, gt=0)
    direction: AnalysisOutcome


class PipelineSnapshot(DomainModel):
    run_id: UUID
    status: str
    decision: PipelineDecision
    intent: OrderIntent | None
    sizing: SizingPlan | None
    risk_reviews: tuple[RiskReview, ...]
    portfolio_review: PortfolioReview | None
    budget: PipelineBudgetUsage
    artifacts: tuple[AgentArtifact, ...]


class PipelineStore(Protocol):
    async def load_inputs(self, run_id: UUID, actor_id: str) -> PipelineInputs: ...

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
    ) -> PipelineSnapshot: ...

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
    ) -> None: ...


class PastResultsSource(Protocol):
    async def past_results(self, symbol: str, now: datetime) -> dict[str, object]: ...


class PipelineBudgetExceeded(RuntimeError):
    pass


_PROVIDER_STATUS_HINTS = {
    401: "API key rejected",
    402: "OpenRouter credits exhausted (add credits)",
    403: "API key not permitted for this model",
    404: "model not found",
    408: "provider timed out",
    429: "rate limited by the provider",
    502: "provider returned an error",
    503: "provider unavailable",
}


def _failure_cause(exc: Exception) -> str:
    if isinstance(exc, ModelProviderRequestError):
        hint = _PROVIDER_STATUS_HINTS.get(exc.status_code, "provider rejected the request")
        detail = " ".join(exc.detail.split())[:160]
        return f"{hint} (HTTP {exc.status_code}): {detail}"
    if isinstance(exc, PipelineBudgetExceeded):
        return "per-run model budget (calls, tokens or cost) was reached"
    if isinstance(exc, ValidationError):
        return "model output failed schema validation after the repair attempt"
    if isinstance(exc, TimeoutError):
        return "model call timed out"
    message = " ".join(str(exc).split())[:160]
    return f"{type(exc).__name__}: {message}" if message else type(exc).__name__


def describe_pipeline_failure(
    exc: Exception,
    *,
    symbol: str,
    run_id: UUID,
    stage: AgentRole,
    model: str,
    reason: NoDecisionReason | None,
) -> str:
    """One readable alert line: what ran, where it broke, why, and what state it was left in."""
    where = (
        "the analyst stage"
        if stage is AgentRole.MARKET_ANALYST
        else stage.value.replace("_", " ").title()
    )
    outcome = (
        f"Run saved as {reason.value}"
        if reason is not None
        else "The market judgment was kept; only the proposal failed"
    )
    return (
        f"{symbol} analysis #{str(run_id)[:8]} failed at {where} on {model}: "
        f"{_failure_cause(exc).rstrip('. ')}. {outcome}; no order was sent."
    )


class _Budget:
    def __init__(self, config: PipelineBudgetConfig) -> None:
        self.config = config
        self.calls = 0
        self.tokens = 0
        self.cost = Decimal(0)

    def reserve_call(self) -> None:
        if self.calls >= self.config.maximum_calls:
            raise PipelineBudgetExceeded("model call limit exhausted")
        self.calls += 1

    def record(self, call: ModelCall[Any]) -> None:
        self.calls += call.attempts - 1
        self.tokens += call.input_tokens + call.output_tokens
        try:
            self.cost += Decimal(call.cost_usd)
        except InvalidOperation as exc:
            raise ValueError("provider returned an invalid cost") from exc
        if self.calls > self.config.maximum_calls:
            raise PipelineBudgetExceeded("model call limit exhausted during schema repair")
        if self.tokens > self.config.maximum_tokens:
            raise PipelineBudgetExceeded("model token budget exhausted")
        if self.cost > self.config.maximum_cost_usd:
            raise PipelineBudgetExceeded("model cost budget exhausted")

    def snapshot(self) -> PipelineBudgetUsage:
        return PipelineBudgetUsage(
            call_limit=self.config.maximum_calls,
            calls_used=self.calls,
            token_limit=self.config.maximum_tokens,
            tokens_used=self.tokens,
            cost_limit_usd=str(self.config.maximum_cost_usd),
            cost_used_usd=str(self.cost),
        )


class AgentPipelineService:
    """Orchestrate bounded agents, deterministic sizing, and durable proposal output."""

    def __init__(
        self,
        runs: RunRepository,
        store: PipelineStore,
        provider: StructuredModelProvider,
        budget_config: PipelineBudgetConfig | None = None,
        *,
        alerter: Alerter | None = None,
        network: str = "PAPER",
        outcomes: PastResultsSource | None = None,
    ) -> None:
        self.outcomes = outcomes
        self.alerter = alerter
        self.network = network
        self.runs = runs
        self.store = store
        self.provider = provider
        self.budget_config = budget_config or PipelineBudgetConfig()

    async def execute(self, run_id: UUID, *, actor_id: str) -> PipelineSnapshot | None:
        """Called after preparation; return the persisted decision and optional intent."""
        log_event(logger, "pipeline_started", run_id=str(run_id), actor_id=actor_id)
        run = await self.runs.get(run_id)
        if run is None:
            return None
        if run.status != "EVIDENCE_READY":
            raise ValueError(f"run must be EVIDENCE_READY, got {run.status}")
        inputs = await self.store.load_inputs(run_id, actor_id)
        common: dict[str, object] = {
            "symbol": run.symbol,
            "as_of": run.as_of.isoformat(),
            "evidence_ids": list(inputs.evidence_ids),
            "evidence": _compact_model_context(inputs.evidence),
            "features": _compact_model_context(inputs.features),
            "deterministic_bias": inputs.direction.value,
            "direction": inputs.direction.value,
            "trader_brief": run.trader_brief,
        }
        budget = _Budget(self.budget_config)
        completed: list[tuple[AgentRole, ModelCall[Any]]] = []
        failure_stage = AgentRole.MARKET_ANALYST
        decision: PipelineDecision | None = None
        try:
            analyst_calls = await asyncio.gather(
                *(
                    self._analyst(role, common, inputs.evidence_ids, budget)
                    for role in (
                        AgentRole.MARKET_ANALYST,
                        AgentRole.DERIVATIVES_ANALYST,
                        AgentRole.SENTIMENT_ANALYST,
                    )
                )
            )
            completed.extend((call.output.role, call) for call in analyst_calls)
            failure_stage = AgentRole.BULL_RESEARCHER
            reports = [call.output for call in analyst_calls]
            debate_payload = {
                **common,
                "analyst_reports": [report.model_dump(mode="json") for report in reports],
            }
            bull_call, bear_call = await asyncio.gather(
                self._debate(
                    AgentRole.BULL_RESEARCHER,
                    debate_payload,
                    inputs.evidence_ids,
                    budget,
                ),
                self._debate(
                    AgentRole.BEAR_RESEARCHER,
                    debate_payload,
                    inputs.evidence_ids,
                    budget,
                ),
            )
            completed.extend(
                (
                    (AgentRole.BULL_RESEARCHER, bull_call),
                    (AgentRole.BEAR_RESEARCHER, bear_call),
                )
            )
            failure_stage = AgentRole.JUDGE
            judge_call = await self._generate(
                PipelineDecision,
                role=AgentRole.JUDGE,
                system_prompt=(
                    "Judge the bull and bear cases using only cited evidence. Return LONG, SHORT, "
                    "or NO_TRADE. NO_TRADE means evidence is sufficient but no cost-adjusted edge "
                    "exists. Never use NO_DECISION; application code owns data and pipeline "
                    "failures. Keep raw evidence IDs in the evidence_ids field, not the prose."
                ),
                input_payload={
                    **common,
                    "bull": bull_call.output.model_dump(mode="json"),
                    "bear": bear_call.output.model_dump(mode="json"),
                },
                evidence_ids=inputs.evidence_ids,
                budget=budget,
            )
            completed.append((AgentRole.JUDGE, judge_call))
            decision = judge_call.output
            if decision.outcome is AnalysisOutcome.NO_DECISION:
                raise ValueError("Judge cannot emit NO_DECISION for a readiness-approved run")

            intent: OrderIntent | None = None
            sizing: SizingPlan | None = None
            risk_reviews: tuple[RiskReview, ...] = ()
            portfolio_review: PortfolioReview | None = None
            if decision.outcome in {AnalysisOutcome.LONG, AnalysisOutcome.SHORT}:
                failure_stage = AgentRole.TRADER
                if inputs.atr is None:
                    raise ValueError("directional decision requires an available ATR feature")
                sizing_config = SizingConfig()
                margin_notional_cap = inputs.available_margin * Decimal(sizing_config.leverage)
                sizing_config = sizing_config.model_copy(
                    update={
                        "maximum_notional": min(
                            sizing_config.maximum_notional,
                            margin_notional_cap,
                        )
                    }
                )
                sizing = calculate_sizing_plan(
                    direction=decision.outcome.value,
                    entry_price=inputs.mark_price,
                    equity=inputs.equity,
                    atr=inputs.atr,
                    hourly_funding_rate=inputs.hourly_funding_rate,
                    config=sizing_config,
                )
                intent = self._build_intent(run.symbol, inputs.mark_price, decision, sizing)
                trader_call = ModelCall(
                    output=intent,
                    model="code/deterministic-risk-sizing-v1",
                    latency_ms=0,
                )
                completed.append((AgentRole.TRADER, trader_call))
                failure_stage = AgentRole.RISK_ADVOCATE
                review_payload = {
                    **common,
                    "decision": decision.model_dump(mode="json"),
                    "intent": intent.model_dump(mode="json"),
                    "sizing": sizing.model_dump(mode="json"),
                    "requested_notional": str(intent.notional),
                }
                advocate_call, skeptic_call = await asyncio.gather(
                    self._risk_review(
                        AgentRole.RISK_ADVOCATE,
                        review_payload,
                        inputs.evidence_ids,
                        budget,
                    ),
                    self._risk_review(
                        AgentRole.RISK_SKEPTIC,
                        review_payload,
                        inputs.evidence_ids,
                        budget,
                    ),
                )
                completed.extend(
                    (
                        (AgentRole.RISK_ADVOCATE, advocate_call),
                        (AgentRole.RISK_SKEPTIC, skeptic_call),
                    )
                )
                risk_reviews = (advocate_call.output, skeptic_call.output)
                failure_stage = AgentRole.PORTFOLIO_MANAGER
                past_results = await self._past_results(run.symbol)
                pm_call = await self._generate(
                    PortfolioReview,
                    role=AgentRole.PORTFOLIO_MANAGER,
                    system_prompt=(
                        "Approve, resize downward, or reject the candidate. Consider both opposing "
                        "risk reviews. You may never enlarge the deterministic candidate notional. "
                        "Keep raw evidence IDs out of the prose rationale. past_results is the "
                        "desk's own scored decision history (fixed 24h horizon, net of assumed "
                        "fees and funding); weigh it as calibration, treat small samples as "
                        "noise, and never use it to enlarge a size or invent a track record "
                        "when it is empty."
                    ),
                    input_payload={
                        **review_payload,
                        "risk_reviews": [review.model_dump(mode="json") for review in risk_reviews],
                        "past_results": past_results,
                    },
                    evidence_ids=(),
                    budget=budget,
                )
                completed.append((AgentRole.PORTFOLIO_MANAGER, pm_call))
                portfolio_review = pm_call.output
                intent, portfolio_review = self._apply_portfolio_review(
                    intent, risk_reviews, portfolio_review
                )

            artifacts = tuple(self._artifact(role, call) for role, call in completed)
            snapshot = await self.store.persist(
                run_id=run_id,
                decision=decision,
                intent=intent,
                sizing=sizing,
                risk_reviews=risk_reviews,
                portfolio_review=portfolio_review,
                budget=budget.snapshot(),
                artifacts=artifacts,
                actor_id=actor_id,
            )
            log_event(
                logger,
                "pipeline_completed",
                run_id=str(run_id),
                actor_id=actor_id,
                outcome=decision.outcome.value,
                status=snapshot.status,
                calls_used=snapshot.budget.calls_used,
                tokens_used=snapshot.budget.tokens_used,
                cost_used_usd=snapshot.budget.cost_used_usd,
            )
            return snapshot
        except Exception as exc:
            if decision is not None:
                reason = None
            elif isinstance(exc, PipelineBudgetExceeded):
                reason = NoDecisionReason.ANALYSIS_BUDGET_EXHAUSTED
            elif failure_stage is AgentRole.JUDGE and isinstance(exc, ValueError):
                reason = NoDecisionReason.JUDGE_OUTPUT_INVALID
            else:
                reason = NoDecisionReason.ANALYSIS_PIPELINE_FAILED
            await self.store.fail(
                run_id,
                actor_id=actor_id,
                decision=decision,
                reason=reason,
                failure_stage=failure_stage,
                detail=type(exc).__name__,
                budget=budget.snapshot(),
                artifacts=tuple(self._artifact(role, call) for role, call in completed),
            )
            logger.exception(
                "pipeline_failed",
                extra={
                    "event": "pipeline_failed",
                    "run_id": str(run_id),
                    "actor_id": actor_id,
                    "failure_stage": failure_stage.value,
                    "error_type": type(exc).__name__,
                },
            )
            await notify(
                self.alerter,
                AlertKind.PIPELINE_FAILURE,
                network=self.network,
                message=describe_pipeline_failure(
                    exc,
                    symbol=run.symbol,
                    run_id=run_id,
                    stage=failure_stage,
                    model=str(getattr(self.provider, "model", "unknown")),
                    reason=reason,
                ),
            )
            raise

    async def _past_results(self, symbol: str) -> dict[str, object]:
        """Scored history for the Portfolio Manager; a failure here must never block the run."""
        if self.outcomes is None:
            return {"scored": 0, "note": "Outcome scoring is not configured for this run."}
        try:
            return await self.outcomes.past_results(symbol, datetime.now(UTC))
        except Exception:
            logger.exception("past_results_failed", extra={"event": "past_results_failed"})
            return {
                "scored": 0,
                "note": "Past results are unavailable right now; do not assume a track record.",
            }

    async def _analyst(
        self,
        role: AgentRole,
        payload: dict[str, object],
        evidence_ids: tuple[str, ...],
        budget: _Budget,
    ) -> ModelCall[AnalystReport]:
        role_guidance = (
            "Treat Fear & Greed and BTC dominance as contextual confirmation, not as a "
            "standalone directional signal. Explain missing or partial sentiment explicitly. "
            if role is AgentRole.SENTIMENT_ANALYST
            else ""
        )
        call = await self._generate(
            AnalystReport,
            role=role,
            system_prompt=(
                f"You are the {role.value}. Analyze only supplied point-in-time evidence. "
                "Do not recalculate deterministic features. Support every conclusion from the "
                "evidence, but keep raw evidence IDs in the evidence_ids field, not the prose. "
                f"{role_guidance}"
            ),
            input_payload=payload,
            evidence_ids=evidence_ids,
            budget=budget,
        )
        if call.output.role is not role:
            raise ValueError(f"{role.value} returned the wrong role")
        return call

    async def _debate(
        self,
        role: AgentRole,
        payload: dict[str, object],
        evidence_ids: tuple[str, ...],
        budget: _Budget,
    ) -> ModelCall[DebateCase]:
        call = await self._generate(
            DebateCase,
            role=role,
            system_prompt=(
                f"You are the {role.value}. Build the strongest evidence-grounded case for your "
                "side and include one direct rebuttal to the opposition. Do not invent facts or "
                "perform sizing. Keep raw evidence IDs in the evidence_ids field, not the prose."
            ),
            input_payload=payload,
            evidence_ids=evidence_ids,
            budget=budget,
        )
        if call.output.role is not role:
            raise ValueError(f"{role.value} returned the wrong role")
        return call

    async def _risk_review(
        self,
        role: AgentRole,
        payload: dict[str, object],
        evidence_ids: tuple[str, ...],
        budget: _Budget,
    ) -> ModelCall[RiskReview]:
        posture = (
            "defend the bounded opportunity"
            if role is AgentRole.RISK_ADVOCATE
            else "challenge the proposal and search for failure modes"
        )
        call = await self._generate(
            RiskReview,
            role=role,
            system_prompt=(
                f"You are the {role.value}; {posture}. Review the code-sized intent using only "
                "cited evidence. You may object or recommend a lower maximum notional, never a "
                "larger one. Keep raw evidence IDs in the evidence_ids field, not the prose."
            ),
            input_payload=payload,
            evidence_ids=evidence_ids,
            budget=budget,
        )
        if call.output.role is not role:
            raise ValueError(f"{role.value} returned the wrong role")
        return call

    async def _generate(
        self,
        output_type: type[OutputT],
        *,
        role: AgentRole,
        system_prompt: str,
        input_payload: dict[str, object],
        evidence_ids: tuple[str, ...],
        budget: _Budget,
    ) -> ModelCall[OutputT]:
        budget.reserve_call()
        call = await self.provider.generate(
            output_type,
            stage=role.value,
            system_prompt=with_untrusted_content_policy(system_prompt),
            input_payload=input_payload,
        )
        budget.record(call)
        if evidence_ids:
            self._validate_evidence(call.output, evidence_ids)
        return call

    @staticmethod
    def _validate_evidence(output: BaseModel, allowed: tuple[str, ...]) -> None:
        references = getattr(output, "evidence_ids", None)
        if references is None:
            return
        if not references:
            raise ValueError("evidence-citing output returned no evidence IDs")
        unknown = set(references) - set(allowed)
        if unknown:
            raise ValueError(f"output cited unknown evidence IDs: {sorted(unknown)}")

    @staticmethod
    def _build_intent(
        symbol: str,
        mark: Decimal,
        decision: PipelineDecision,
        sizing: SizingPlan,
    ) -> OrderIntent:
        is_long = decision.outcome is AnalysisOutcome.LONG
        invalidation = "; ".join(decision.invalidation_conditions) or (
            "The mark reaches the deterministic stop or the cited evidence becomes stale."
        )
        return OrderIntent(
            intent_id=uuid4(),
            revision=1,
            created_at=datetime.now(UTC),
            symbol=symbol,
            side=Side.BUY if is_long else Side.SELL,
            notional=sizing.notional,
            order_type=OrderType.LIMIT,
            limit_price=mark,
            leverage=sizing.leverage,
            stop_loss=sizing.stop_loss,
            take_profit=sizing.take_profit,
            reduce_only=False,
            time_in_force=TimeInForce.GTC,
            thesis=decision.summary,
            invalidation_condition=invalidation,
        )

    @staticmethod
    def _apply_portfolio_review(
        intent: OrderIntent,
        risk_reviews: tuple[RiskReview, ...],
        review: PortfolioReview,
    ) -> tuple[OrderIntent | None, PortfolioReview]:
        if review.action == "REJECT":
            return None, review
        ceiling = intent.notional
        for risk_review in risk_reviews:
            if risk_review.maximum_notional is None:
                continue
            try:
                proposed_ceiling = Decimal(risk_review.maximum_notional)
            except InvalidOperation as exc:
                raise ValueError("risk review returned invalid maximum_notional") from exc
            if proposed_ceiling <= 0:
                raise ValueError("risk review maximum_notional must be positive")
            ceiling = min(ceiling, proposed_ceiling)
        try:
            requested = (
                Decimal(review.approved_notional)
                if review.approved_notional is not None
                else intent.notional
            )
        except InvalidOperation as exc:
            raise ValueError("Portfolio Manager returned invalid approved_notional") from exc
        if requested <= 0:
            raise ValueError("Portfolio Manager approved_notional must be positive")
        approved = min(intent.notional, ceiling, requested)
        if approved == intent.notional:
            return intent, review
        constrained_review = review.model_copy(
            update={
                "action": "RESIZE",
                "approved_notional": str(approved),
                "rationale": f"{review.rationale} Deterministic reviewer ceiling enforced.",
            }
        )
        return intent.model_copy(
            update={"intent_id": uuid4(), "notional": approved, "revision": 2}
        ), constrained_review

    @staticmethod
    def _artifact(role: AgentRole, call: ModelCall[Any]) -> AgentArtifact:
        return AgentArtifact(
            role=role,
            model=call.model,
            latency_ms=call.latency_ms,
            input_tokens=call.input_tokens,
            output_tokens=call.output_tokens,
            cost_usd=call.cost_usd,
            attempts=call.attempts,
            output=call.output.model_dump(mode="json"),
        )
