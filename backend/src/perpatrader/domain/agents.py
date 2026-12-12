from enum import StrEnum

from pydantic import Field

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
    outcome: AnalysisOutcome
    confidence: int = Field(ge=0, le=100)
    summary: str = Field(min_length=1, max_length=1_500)
    evidence_ids: tuple[str, ...]
    no_trade_reason: str | None = None


class PortfolioReview(DomainModel):
    action: str = Field(pattern="^(APPROVE|RESIZE|REJECT)$")
    approved_notional: str | None = None
    rationale: str = Field(min_length=1, max_length=1_000)


class AgentArtifact(DomainModel):
    role: AgentRole
    model: str
    latency_ms: int = Field(ge=0)
    input_tokens: int = Field(ge=0)
    output_tokens: int = Field(ge=0)
    cost_usd: str
    output: dict[str, object]
