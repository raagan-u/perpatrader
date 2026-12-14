from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from perpatrader.domain.latency import LatencyReport, build_latency_report
from perpatrader.infrastructure.db.models import OrderRecord

MAX_SAMPLES = 5_000


class SqlAlchemyLatencyReader:
    """Aggregate stored per-order latencies for exactly one network; networks never mix."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def report(self, network: str) -> LatencyReport:
        samples = (
            await self.session.scalars(
                select(OrderRecord.latency_ms)
                .where(OrderRecord.network == network, OrderRecord.latency_ms.is_not(None))
                .order_by(OrderRecord.created_at.desc())
                .limit(MAX_SAMPLES)
            )
        ).all()
        return build_latency_report(network, [value for value in samples if value is not None])
