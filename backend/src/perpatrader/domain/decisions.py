from datetime import timedelta
from enum import StrEnum

from pydantic import AwareDatetime, Field, model_validator

from perpatrader.domain.common import DomainModel, ensure_utc


class AnalysisOutcome(StrEnum):
    LONG = "LONG"
    SHORT = "SHORT"
    NO_TRADE = "NO_TRADE"
    NO_DECISION = "NO_DECISION"


class NoDecisionReason(StrEnum):
    CRITICAL_DATA_MISSING = "CRITICAL_DATA_MISSING"
    CRITICAL_DATA_STALE = "CRITICAL_DATA_STALE"
    CRITICAL_DATA_FROM_FUTURE = "CRITICAL_DATA_FROM_FUTURE"
    ANALYSIS_PIPELINE_FAILED = "ANALYSIS_PIPELINE_FAILED"
    JUDGE_OUTPUT_INVALID = "JUDGE_OUTPUT_INVALID"
    ANALYSIS_BUDGET_EXHAUSTED = "ANALYSIS_BUDGET_EXHAUSTED"


class ReadinessReason(StrEnum):
    AVAILABLE = "AVAILABLE"
    MISSING = "MISSING"
    STALE = "STALE"
    FROM_FUTURE = "FROM_FUTURE"


class DataRequirement(DomainModel):
    name: str = Field(min_length=1)
    critical: bool
    available_at: AwareDatetime | None
    max_age: timedelta = Field(gt=timedelta(0))
    source_id: str | None = None


class ReadinessCheck(DomainModel):
    name: str
    critical: bool
    passed: bool
    reason: ReadinessReason
    age_seconds: int | None
    source_id: str | None


class ReadinessReport(DomainModel):
    policy_version: str = "decision-readiness-v1"
    as_of: AwareDatetime
    ready: bool
    checks: tuple[ReadinessCheck, ...]
    degradations: tuple[str, ...]
    no_decision_reason: NoDecisionReason | None

    @model_validator(mode="after")
    def validate_consistency(self) -> "ReadinessReport":
        if self.ready == (self.no_decision_reason is not None):
            raise ValueError("ready and no_decision_reason are inconsistent")
        return self


class DecisionReadinessPolicy:
    """Convert evidence presence and age into a fail-closed pre-model verdict."""

    version = "decision-readiness-v1"

    def evaluate(
        self, *, as_of: AwareDatetime, requirements: tuple[DataRequirement, ...]
    ) -> ReadinessReport:
        """Preparation persists every returned check for audit and Run UI display."""
        as_of_utc = ensure_utc(as_of)
        checks: list[ReadinessCheck] = []

        for requirement in requirements:
            if requirement.available_at is None:
                checks.append(
                    ReadinessCheck(
                        name=requirement.name,
                        critical=requirement.critical,
                        passed=False,
                        reason=ReadinessReason.MISSING,
                        age_seconds=None,
                        source_id=requirement.source_id,
                    )
                )
                continue

            age = as_of_utc - ensure_utc(requirement.available_at)
            if age < timedelta(0):
                check_reason = ReadinessReason.FROM_FUTURE
                passed = False
            elif age > requirement.max_age:
                check_reason = ReadinessReason.STALE
                passed = False
            else:
                check_reason = ReadinessReason.AVAILABLE
                passed = True

            checks.append(
                ReadinessCheck(
                    name=requirement.name,
                    critical=requirement.critical,
                    passed=passed,
                    reason=check_reason,
                    age_seconds=max(0, int(age.total_seconds())),
                    source_id=requirement.source_id,
                )
            )

        failed_critical = [check for check in checks if check.critical and not check.passed]
        degradations = tuple(
            check.name for check in checks if not check.critical and not check.passed
        )
        no_decision_reason: NoDecisionReason | None = None
        if any(check.reason is ReadinessReason.FROM_FUTURE for check in failed_critical):
            no_decision_reason = NoDecisionReason.CRITICAL_DATA_FROM_FUTURE
        elif any(check.reason is ReadinessReason.MISSING for check in failed_critical):
            no_decision_reason = NoDecisionReason.CRITICAL_DATA_MISSING
        elif failed_critical:
            no_decision_reason = NoDecisionReason.CRITICAL_DATA_STALE

        return ReadinessReport(
            policy_version=self.version,
            as_of=as_of,
            ready=not failed_critical,
            checks=tuple(checks),
            degradations=degradations,
            no_decision_reason=no_decision_reason,
        )


class JudgeDecision(DomainModel):
    verdict: AnalysisOutcome
    confidence: int = Field(ge=0, le=100)
    summary: str = Field(min_length=1)
    evidence_ids: tuple[str, ...]
    no_trade_reason: str | None = None
    no_decision_reason: NoDecisionReason | None = None

    @model_validator(mode="after")
    def validate_reason(self) -> "JudgeDecision":
        if self.verdict is AnalysisOutcome.NO_TRADE:
            if not self.no_trade_reason or self.no_decision_reason is not None:
                raise ValueError("NO_TRADE requires only no_trade_reason")
        elif self.verdict is AnalysisOutcome.NO_DECISION:
            if self.no_decision_reason is None or self.no_trade_reason is not None:
                raise ValueError("NO_DECISION requires only no_decision_reason")
        elif self.no_trade_reason is not None or self.no_decision_reason is not None:
            raise ValueError("directional verdicts cannot carry non-directional reasons")
        return self

    def validate_against(self, readiness: ReadinessReport) -> None:
        if self.verdict is AnalysisOutcome.NO_DECISION and readiness.no_decision_reason != (
            self.no_decision_reason
        ):
            raise ValueError("NO_DECISION reason is not supported by the readiness report")
