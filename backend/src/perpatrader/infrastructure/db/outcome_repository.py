import logging
from datetime import datetime, timedelta
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from perpatrader.domain.outcomes import (
    EVALUATOR_VERSION,
    HORIZON_HOURS,
    UNSCORABLE,
    OutcomeAssumptions,
    build_past_results,
    score_signal,
)
from perpatrader.infrastructure.db.models import (
    AnalysisRun,
    DecisionOutcomeRecord,
    FundingRateObservation,
    PerpMarketSnapshot,
)
from perpatrader.observability import log_event

logger = logging.getLogger(__name__)

SCORED_OUTCOMES = ("LONG", "SHORT", "NO_TRADE")
ENTRY_MAX_AGE = timedelta(hours=1)
EXIT_MAX_LAG = timedelta(hours=2)
UNSCORABLE_AFTER = timedelta(hours=6)  # stop retrying once the exit price can no longer arrive
MIN_FUNDING_EVENTS = 20  # of ~24 hourly settlements; otherwise fall back to live snapshots


class SqlAlchemyOutcomeStore:
    """Score decisions once their 24h horizon has passed, and summarise the record for the PM."""

    def __init__(
        self, session: AsyncSession, assumptions: OutcomeAssumptions | None = None
    ) -> None:
        self.session = session
        self.assumptions = assumptions or OutcomeAssumptions()

    async def score_due(self, now: datetime, *, limit: int = 50) -> int:
        """Persist a score for each unscored decision older than the horizon; return how many."""
        already = select(DecisionOutcomeRecord.run_id).where(
            DecisionOutcomeRecord.evaluator_version == EVALUATOR_VERSION
        )
        runs = (
            await self.session.scalars(
                select(AnalysisRun)
                .where(
                    AnalysisRun.analysis_outcome.in_(SCORED_OUTCOMES),
                    AnalysisRun.as_of <= now - timedelta(hours=HORIZON_HOURS),
                    AnalysisRun.id.not_in(already),
                )
                .order_by(AnalysisRun.as_of.desc())
                .limit(limit)
            )
        ).all()
        written = 0
        for run in runs:
            record = await self._score(run, now)
            if record is not None:
                self.session.add(record)
                written += 1
        try:
            await self.session.commit()
        except IntegrityError:  # another request scored the same run first; nothing is lost
            await self.session.rollback()
            return 0
        if written:
            log_event(logger, "decision_outcomes_scored", count=written)
        return written

    async def past_results(self, symbol: str, now: datetime) -> dict[str, object]:
        await self.score_due(now)
        rows = (
            await self.session.execute(
                select(DecisionOutcomeRecord, AnalysisRun.as_of)
                .join(AnalysisRun, AnalysisRun.id == DecisionOutcomeRecord.run_id)
                .where(DecisionOutcomeRecord.evaluator_version == EVALUATOR_VERSION)
                .order_by(AnalysisRun.as_of.desc())
                .limit(200)
            )
        ).all()
        return build_past_results(
            [
                {
                    "run_id": record.run_id,
                    "symbol": record.symbol,
                    "outcome": record.analysis_outcome,
                    "net_bps": record.net_bps if record.net_bps is not None else "0",
                    "label": record.label,
                }
                for record, _as_of in rows
            ],
            symbol=symbol,
            assumptions=self.assumptions,
        )

    async def _score(self, run: AnalysisRun, now: datetime) -> DecisionOutcomeRecord | None:
        horizon_end = run.as_of + timedelta(hours=HORIZON_HOURS)
        entry = await self.session.scalar(
            select(PerpMarketSnapshot)
            .where(
                PerpMarketSnapshot.network == run.analysis_network,
                PerpMarketSnapshot.symbol == run.symbol,
                PerpMarketSnapshot.available_at <= run.as_of,
                PerpMarketSnapshot.observed_at >= run.as_of - ENTRY_MAX_AGE,
            )
            .order_by(PerpMarketSnapshot.observed_at.desc())
            .limit(1)
        )
        exit_ = await self.session.scalar(
            select(PerpMarketSnapshot)
            .where(
                PerpMarketSnapshot.network == run.analysis_network,
                PerpMarketSnapshot.symbol == run.symbol,
                PerpMarketSnapshot.observed_at >= horizon_end,
                PerpMarketSnapshot.observed_at <= horizon_end + EXIT_MAX_LAG,
                PerpMarketSnapshot.available_at <= now,
            )
            .order_by(PerpMarketSnapshot.observed_at.asc())
            .limit(1)
        )
        base = {
            "run_id": run.id,
            "symbol": run.symbol,
            "analysis_outcome": run.analysis_outcome,
            "evaluator_version": EVALUATOR_VERSION,
            "horizon_hours": HORIZON_HOURS,
        }
        if entry is None or exit_ is None:
            if now < horizon_end + UNSCORABLE_AFTER:
                return None  # the exit price may still arrive
            missing = "entry" if entry is None else "exit"
            return DecisionOutcomeRecord(
                **base, label=UNSCORABLE, detail={"reason": f"no {missing} mark within tolerance"}
            )
        funding_sum, funding_source = await self._funding(run, horizon_end, now)
        score = score_signal(
            outcome=str(run.analysis_outcome),
            entry_mark=entry.mark_price,
            exit_mark=exit_.mark_price,
            funding_rate_sum=funding_sum,
            assumptions=self.assumptions,
        )
        return DecisionOutcomeRecord(
            **base,
            label=score.label,
            entry_mark=entry.mark_price,
            exit_mark=exit_.mark_price,
            entry_observed_at=entry.observed_at,
            exit_observed_at=exit_.observed_at,
            gross_bps=score.gross_bps,
            fees_bps=score.fees_bps,
            funding_bps=score.funding_bps,
            net_bps=score.net_bps,
            funding_source=funding_source,
            detail={
                "taker_fee_bps": str(self.assumptions.taker_fee_bps),
                "slippage_bps": str(self.assumptions.slippage_bps),
                "funding_rate_sum": str(funding_sum),
            },
        )

    async def _funding(
        self, run: AnalysisRun, horizon_end: datetime, now: datetime
    ) -> tuple[Decimal, str]:
        """Funding over the horizon: settled venue history if complete, else live-feed estimate."""
        count, total = (
            await self.session.execute(
                select(func.count(), func.coalesce(func.sum(FundingRateObservation.rate), 0)).where(
                    FundingRateObservation.network == run.analysis_network,
                    FundingRateObservation.symbol == run.symbol,
                    FundingRateObservation.event_time > run.as_of,
                    FundingRateObservation.event_time <= horizon_end,
                    FundingRateObservation.available_at <= now,
                )
            )
        ).one()
        if count >= MIN_FUNDING_EVENTS:
            return Decimal(total), "venue_history"
        snapshots, average = (
            await self.session.execute(
                select(func.count(), func.avg(PerpMarketSnapshot.funding_rate)).where(
                    PerpMarketSnapshot.network == run.analysis_network,
                    PerpMarketSnapshot.symbol == run.symbol,
                    PerpMarketSnapshot.observed_at > run.as_of,
                    PerpMarketSnapshot.observed_at <= horizon_end,
                    PerpMarketSnapshot.available_at <= now,
                )
            )
        ).one()
        if snapshots:
            return Decimal(average) * HORIZON_HOURS, "live_snapshots"
        return Decimal(0), "none"
