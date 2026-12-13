from decimal import Decimal, InvalidOperation
from enum import StrEnum

from pydantic import Field, model_validator

from perpatrader.domain.common import DomainModel
from perpatrader.domain.decisions import AnalysisOutcome


class AgentRole(StrEnum):
    MARKET_ANALYST = "MARKET_ANALYST"
    DERIVATIVES_ANALYST = "DERIVATIVES_ANALYST"
    SENTIMENT_ANALYST = "SENTIMENT_ANALYST"
    BULL_RESEARCHER = "BULL_RESEARCHER"
    BEAR_RESEARCHER = "BEAR_RESEARCHER"
    JUDGE = "JUDGE"
    TRADER = "TRADER"
    RISK_ADVOCATE = "RISK_ADVOCATE"
    RISK_SKEPTIC = "RISK_SKEPTIC"
    PORTFOLIO_MANAGER = "PORTFOLIO_MANAGER"


class AnalystReport(DomainModel):
    role: AgentRole
    stance: int = Field(ge=-100, le=100)
    confidence: int = Field(ge=0, le=100)
    summary: str = Field(min_length=1, max_length=1_500)
    evidence_ids: tuple[str, ...]
    risks: tuple[str, ...] = ()


class DebateCase(DomainModel):
    role: AgentRole
    side: str = Field(pattern="^(BULL|BEAR)$")
    strength: int = Field(ge=0, le=100)
    thesis: str = Field(min_length=1, max_length=1_500)
    evidence_ids: tuple[str, ...]
    rebuttal: str = Field(min_length=1, max_length=1_000)


class PipelineDecision(DomainModel):
    """Judge output persisted as the run's analysis outcome before proposal handling."""

    outcome: AnalysisOutcome
    confidence: int = Field(ge=0, le=100)
    summary: str = Field(min_length=1, max_length=1_500)
    evidence_ids: tuple[str, ...]
    no_trade_reason: str | None = None
    unresolved_disagreements: tuple[str, ...] = ()
    invalidation_conditions: tuple[str, ...] = ()

    @model_validator(mode="after")
    def validate_reason(self) -> "PipelineDecision":
        if self.outcome is AnalysisOutcome.NO_TRADE and not self.no_trade_reason:
            raise ValueError("NO_TRADE requires no_trade_reason")
        if self.outcome is not AnalysisOutcome.NO_TRADE and self.no_trade_reason is not None:
            raise ValueError("only NO_TRADE may carry no_trade_reason")
        return self


class RiskReview(DomainModel):
    role: AgentRole
    verdict: str = Field(pattern="^(SUPPORT|OBJECT)$")
    risk_score: int = Field(ge=0, le=100)
    maximum_notional: str | None = None
    summary: str = Field(min_length=1, max_length=1_500)
    conditions: tuple[str, ...] = ()
    evidence_ids: tuple[str, ...]

    @model_validator(mode="after")
    def validate_risk_contract(self) -> "RiskReview":
        if self.role not in {AgentRole.RISK_ADVOCATE, AgentRole.RISK_SKEPTIC}:
            raise ValueError("risk review requires a risk reviewer role")
        if self.maximum_notional is not None:
            try:
                value = Decimal(self.maximum_notional)
            except InvalidOperation as exc:
                raise ValueError("maximum_notional must be a decimal") from exc
            if value <= 0:
                raise ValueError("maximum_notional must be positive")
        return self


class PortfolioReview(DomainModel):
    action: str = Field(pattern="^(APPROVE|RESIZE|REJECT)$")
    approved_notional: str | None = None
    rationale: str = Field(min_length=1, max_length=1_000)
    conditions: tuple[str, ...] = ()

    @model_validator(mode="after")
    def validate_action(self) -> "PortfolioReview":
        if self.action == "RESIZE" and self.approved_notional is None:
            raise ValueError("RESIZE requires approved_notional")
        if self.action == "REJECT" and self.approved_notional is not None:
            raise ValueError("REJECT cannot approve notional")
        return self


class AgentArtifact(DomainModel):
    role: AgentRole
    model: str
    latency_ms: int = Field(ge=0)
    input_tokens: int = Field(ge=0)
    output_tokens: int = Field(ge=0)
    cost_usd: str
    attempts: int = Field(default=1, ge=1, le=3)
    output: dict[str, object]


class PipelineBudgetUsage(DomainModel):
    call_limit: int = Field(ge=1)
    calls_used: int = Field(ge=0)
    token_limit: int = Field(ge=1)
    tokens_used: int = Field(ge=0)
    cost_limit_usd: str
    cost_used_usd: str
