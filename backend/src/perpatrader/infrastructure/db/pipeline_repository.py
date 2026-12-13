from decimal import Decimal
from typing import Any
from uuid import NAMESPACE_URL, UUID, uuid5

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from perpatrader.application.account_capacity import SizingAccountCapacitySource
from perpatrader.application.pipeline import PipelineInputs, PipelineSnapshot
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
from perpatrader.infrastructure.db.models import (
    AgentArtifactRecord,
    AnalysisRun,
    AuditEvent,
    DecisionRecord,
    EvidenceItem,
    OrderIntentRecord,
    RunEvent,
    RunFeatureRecord,
)


class SqlAlchemyPipelineStore:
    """Bridge frozen run data to the pipeline and persist its terminal output."""
    def __init__(
        self,
        session: AsyncSession,
        account_capacity: SizingAccountCapacitySource,
    ) -> None:
        self.session = session
        self.account_capacity = account_capacity

    async def load_inputs(self, run_id: UUID, actor_id: str) -> PipelineInputs:
        """Return frozen evidence/features plus current sizing capacity to the pipeline."""
        evidence = (
            await self.session.scalars(
                select(EvidenceItem)
                .where(EvidenceItem.run_id == run_id)
                .order_by(EvidenceItem.kind)
            )
        ).all()
        feature_rows = (
            await self.session.scalars(
                select(RunFeatureRecord).where(RunFeatureRecord.run_id == run_id)
            )
        ).all()
        context = next((item for item in evidence if item.kind == "PERP_CONTEXT"), None)
        if context is None:
            raise ValueError("prepared run has no PERP_CONTEXT evidence")
        mark = Decimal(str(context.payload["mark_price"]))
        oracle = Decimal(str(context.payload["oracle_price"]))
        crowding = next((row.value for row in feature_rows if row.name == "crowding_score"), {})
        volatility = next((row.value for row in feature_rows if row.name == "atr_volatility"), {})
        atr_value = volatility.get("atr") if isinstance(volatility, dict) else None
        account = await self.account_capacity.load(actor_id)
        score = crowding.get("score") if isinstance(crowding, dict) else None
        if isinstance(score, (int, float)) and abs(score) >= 60:
            direction = AnalysisOutcome.SHORT if score > 0 else AnalysisOutcome.LONG
        else:
            direction = AnalysisOutcome.LONG if mark <= oracle else AnalysisOutcome.SHORT
        return PipelineInputs(
            evidence_ids=tuple(str(item.id) for item in evidence),
            evidence={item.kind: item.payload for item in evidence},
            features={row.name: row.value for row in feature_rows},
            mark_price=mark,
            hourly_funding_rate=Decimal(str(context.payload["funding_rate"])),
            equity=account.equity,
            available_margin=account.available_margin,
            atr=Decimal(str(atr_value)) if atr_value is not None else None,
            direction=direction,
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
        """Commit validated artifacts, decision, optional intent, event, and audit."""
        run = await self.session.get(AnalysisRun, run_id, with_for_update=True)
        if run is None:
            raise LookupError(str(run_id))
        await self.session.execute(
            delete(AgentArtifactRecord).where(AgentArtifactRecord.run_id == run_id)
        )
        self.session.add_all(
            AgentArtifactRecord(
                id=uuid5(NAMESPACE_URL, f"perpatrader:{run_id}:agent:{artifact.role.value}"),
                run_id=run_id,
                role=artifact.role.value,
                model=artifact.model,
                latency_ms=artifact.latency_ms,
                input_tokens=artifact.input_tokens,
                output_tokens=artifact.output_tokens,
                cost_usd=Decimal(artifact.cost_usd),
                artifact=artifact.output,
            )
            for artifact in artifacts
        )
        decision_values: dict[str, Any] = {
            "id": uuid5(NAMESPACE_URL, f"perpatrader:{run_id}:decision"),
            "run_id": run_id,
            "outcome": decision.outcome.value,
            "confidence": decision.confidence,
            "summary": decision.summary,
            "no_trade_reason": decision.no_trade_reason,
            "no_decision_reason": None,
            "evidence_ids": list(decision.evidence_ids),
            "artifact": decision.model_dump(mode="json"),
        }
        await self.session.execute(
            insert(DecisionRecord)
            .values(**decision_values)
            .on_conflict_do_update(
                index_elements=[DecisionRecord.run_id],
                set_={
                    key: value
                    for key, value in decision_values.items()
                    if key not in {"id", "run_id"}
                },
            )
        )
        if intent is not None:
            self.session.add(
                OrderIntentRecord(
                    id=intent.intent_id,
                    run_id=run_id,
                    revision=intent.revision,
                    symbol=intent.symbol,
                    side=intent.side.value,
                    notional=intent.notional,
                    order_type=intent.order_type.value,
                    limit_price=intent.limit_price,
                    leverage=intent.leverage,
                    stop_loss=intent.stop_loss,
                    take_profit=intent.take_profit,
                    reduce_only=intent.reduce_only,
                    time_in_force=intent.time_in_force.value,
                    thesis=intent.thesis,
                    invalidation_condition=intent.invalidation_condition,
                )
            )
        run.analysis_outcome = decision.outcome.value
        if intent is not None:
            run.status = "AWAITING_APPROVAL"
            run.proposal_disposition = "PENDING"
        elif portfolio_review is not None and portfolio_review.action == "REJECT":
            run.status = "PM_REJECTED"
            run.proposal_disposition = "PM_REJECTED"
        else:
            run.status = decision.outcome.value
            run.proposal_disposition = "NOT_CREATED"
        payload: dict[str, Any] = {
            "status": run.status,
            "decision": decision.model_dump(mode="json"),
            "intent": intent.model_dump(mode="json") if intent else None,
            "sizing": sizing.model_dump(mode="json") if sizing else None,
            "risk_reviews": [review.model_dump(mode="json") for review in risk_reviews],
            "portfolio_review": portfolio_review.model_dump(mode="json")
            if portfolio_review
            else None,
            "budget": budget.model_dump(mode="json"),
            "agents": [artifact.model_dump(mode="json") for artifact in artifacts],
        }
        self.session.add_all(
            [
                RunEvent(run_id=run_id, event_type="PIPELINE_COMPLETED", payload=payload),
                AuditEvent(
                    actor_id=actor_id,
                    action="PIPELINE_COMPLETED",
                    resource_type="analysis_run",
                    resource_id=str(run_id),
                    payload=payload,
                ),
            ]
        )
        await self.session.commit()
        return PipelineSnapshot(
            run_id=run_id,
            status=run.status,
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
        """Preserve completed work and record correct pre- or post-Judge failure state."""
        run = await self.session.get(AnalysisRun, run_id, with_for_update=True)
        if run is None:
            return
        if decision is None:
            if reason is None:
                raise ValueError("pre-decision pipeline failure requires a reason")
            run.status = "NO_DECISION"
            run.analysis_outcome = "NO_DECISION"
            run.no_decision_reason = reason.value
            run.proposal_disposition = "NOT_CREATED"
        else:
            run.status = "PROPOSAL_FAILED"
            run.analysis_outcome = decision.outcome.value
            run.no_decision_reason = None
            run.proposal_disposition = "FAILED"
            decision_values: dict[str, Any] = {
                "id": uuid5(NAMESPACE_URL, f"perpatrader:{run_id}:decision"),
                "run_id": run_id,
                "outcome": decision.outcome.value,
                "confidence": decision.confidence,
                "summary": decision.summary,
                "no_trade_reason": decision.no_trade_reason,
                "no_decision_reason": None,
                "evidence_ids": list(decision.evidence_ids),
                "artifact": decision.model_dump(mode="json"),
            }
            await self.session.execute(
                insert(DecisionRecord)
                .values(**decision_values)
                .on_conflict_do_update(
                    index_elements=[DecisionRecord.run_id],
                    set_={
                        key: value
                        for key, value in decision_values.items()
                        if key not in {"id", "run_id"}
                    },
                )
            )
        if artifacts:
            await self.session.execute(
                delete(AgentArtifactRecord).where(AgentArtifactRecord.run_id == run_id)
            )
            self.session.add_all(
                AgentArtifactRecord(
                    id=uuid5(NAMESPACE_URL, f"perpatrader:{run_id}:agent:{artifact.role.value}"),
                    run_id=run_id,
                    role=artifact.role.value,
                    model=artifact.model,
                    latency_ms=artifact.latency_ms,
                    input_tokens=artifact.input_tokens,
                    output_tokens=artifact.output_tokens,
                    cost_usd=Decimal(artifact.cost_usd),
                    artifact=artifact.output,
                )
                for artifact in artifacts
            )
        payload = {
            "reason": detail,
            "analysis_outcome": decision.outcome.value if decision else "NO_DECISION",
            "no_decision_reason": reason.value if reason else None,
            "failure_stage": failure_stage.value,
            "budget": budget.model_dump(mode="json"),
            "completed_agents": [artifact.role.value for artifact in artifacts],
        }
        self.session.add_all(
            [
                RunEvent(run_id=run_id, event_type="PIPELINE_FAILED", payload=payload),
                AuditEvent(
                    actor_id=actor_id,
                    action="PIPELINE_FAILED",
                    resource_type="analysis_run",
                    resource_id=str(run_id),
                    payload=payload,
                ),
            ]
        )
        await self.session.commit()
