from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from perpatrader.domain.market import CandleObservation, MarketEvidenceBatch
from perpatrader.infrastructure.db.models import (
    FormingCandleObservation,
    FundingRateObservation,
    MarketCandle,
    OrderBookSnapshot,
    PerpMarketSnapshot,
)


class SqlAlchemyMarketDataRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def store(self, batch: MarketEvidenceBatch) -> None:
        completed = [candle for candle in batch.candles if candle.is_final]
        forming = [candle for candle in batch.candles if not candle.is_final]
        await self._insert_candles(MarketCandle, batch, completed)
        await self._insert_candles(FormingCandleObservation, batch, forming)

        if batch.funding:
            values = [
                {
                    "source_id": item.source_id,
                    "source": batch.source,
                    "network": batch.network,
                    "symbol": item.symbol,
                    "event_time": item.event_time,
                    "available_at": item.available_at,
                    "ingested_at": item.ingested_at,
                    "rate": item.rate,
                    "premium": item.premium,
                }
                for item in batch.funding
            ]
            statement = insert(FundingRateObservation).values(values)
            await self.session.execute(
                statement.on_conflict_do_nothing(index_elements=["source_id"])
            )

        context = batch.context
        context_statement = insert(PerpMarketSnapshot).values(
            source_id=context.source_id,
            source=batch.source,
            network=batch.network,
            symbol=context.symbol,
            observed_at=context.observed_at,
            available_at=context.available_at,
            ingested_at=context.ingested_at,
            mark_price=context.mark_price,
            oracle_price=context.oracle_price,
            mid_price=context.mid_price,
            funding_rate=context.funding_rate,
            open_interest=context.open_interest,
            day_notional_volume=context.day_notional_volume,
        )
        await self.session.execute(
            context_statement.on_conflict_do_nothing(index_elements=["source_id"])
        )

        book = batch.order_book
        book_statement = insert(OrderBookSnapshot).values(
            source_id=book.source_id,
            source=batch.source,
            network=batch.network,
            symbol=book.symbol,
            observed_at=book.observed_at,
            available_at=book.available_at,
            ingested_at=book.ingested_at,
            bids=[level.model_dump(mode="json") for level in book.bids],
            asks=[level.model_dump(mode="json") for level in book.asks],
        )
        await self.session.execute(
            book_statement.on_conflict_do_nothing(index_elements=["source_id"])
        )
        await self.session.commit()

    async def _insert_candles(
        self,
        model: type[MarketCandle] | type[FormingCandleObservation],
        batch: MarketEvidenceBatch,
        candles: list[CandleObservation],
    ) -> None:
        if not candles:
            return
        values = [
            {
                "source_id": candle.source_id,
                "source": batch.source,
                "network": batch.network,
                "symbol": candle.symbol,
                "interval": candle.interval,
                "open_time": candle.open_time,
                "close_time": candle.close_time,
                "available_at": candle.available_at,
                "ingested_at": candle.ingested_at,
                "open": candle.open,
                "high": candle.high,
                "low": candle.low,
                "close": candle.close,
                "volume": candle.volume,
                "trade_count": candle.trade_count,
            }
            for candle in candles
        ]
        statement = insert(model).values(values)
        await self.session.execute(statement.on_conflict_do_nothing(index_elements=["source_id"]))
