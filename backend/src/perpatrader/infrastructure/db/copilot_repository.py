from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from perpatrader.application.copilot import CopilotCandle, CopilotRunContext
from perpatrader.infrastructure.db.models import AnalysisRun, DecisionRecord, MarketCandle


class SqlAlchemyCopilotContextReader:
    """Load compact, decision-bearing run context for read-only questions."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def recent_runs(self, *, limit: int) -> tuple[CopilotRunContext, ...]:
        statement = (
            select(AnalysisRun, DecisionRecord)
            .outerjoin(DecisionRecord, DecisionRecord.run_id == AnalysisRun.id)
            .order_by(AnalysisRun.created_at.desc())
            .limit(limit)
        )
        rows = (await self.session.execute(statement)).all()
        return tuple(
            CopilotRunContext(
                run_id=str(run.id),
                symbol=run.symbol,
                status=run.status,
                analysis_outcome=run.analysis_outcome,
                proposal_disposition=run.proposal_disposition,
                as_of=run.as_of.isoformat(),
                decision_summary=None if decision is None else decision.summary,
                confidence=None if decision is None else decision.confidence,
                no_trade_reason=None if decision is None else decision.no_trade_reason,
                no_decision_reason=run.no_decision_reason,
            )
            for run, decision in rows
        )

    async def recent_candles(
        self, *, symbol: str, network: str, interval: str, hours: int
    ) -> tuple[CopilotCandle, ...]:
        """Return only completed candles inside the requested bounded time window."""
        now = datetime.now(UTC)
        statement = (
            select(MarketCandle)
            .where(
                MarketCandle.symbol == symbol,
                MarketCandle.network == network,
                MarketCandle.interval == interval,
                MarketCandle.close_time >= now - timedelta(hours=hours),
                MarketCandle.available_at <= now,
            )
            .order_by(MarketCandle.open_time)
            .limit(min(hours * 4 + 1, 97))
        )
        rows = (await self.session.scalars(statement)).all()
        return tuple(
            CopilotCandle(
                open_time=row.open_time.isoformat(),
                close_time=row.close_time.isoformat(),
                open=row.open,
                high=row.high,
                low=row.low,
                close=row.close,
                volume=row.volume,
            )
            for row in rows
        )
