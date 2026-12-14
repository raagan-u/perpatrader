from datetime import UTC, datetime, timedelta

from pydantic import AwareDatetime
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from perpatrader.domain.market import (
    BookLevel,
    CandleObservation,
    FearGreedObservation,
    FundingObservation,
    GlobalSentimentObservation,
    LiveMarketQuote,
    LiveMarketUpdate,
    MarketEvidenceBatch,
    OrderBookObservation,
    PerpContextObservation,
    PointInTimeMarketData,
)
from perpatrader.infrastructure.db.models import (
    FormingCandleObservation,
    FundingRateObservation,
    MarketCandle,
    OrderBookSnapshot,
    PerpMarketSnapshot,
    SentimentObservationRecord,
)


class SqlAlchemyMarketDataRepository:
    """Store normalized market updates and serve live or point-in-time reads."""

    _INSERT_BATCH_SIZE = 1_000

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def store(self, batch: MarketEvidenceBatch) -> None:
        """Persist one REST collection idempotently, then commit it for preparation."""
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
        if batch.sentiment is not None:
            sentiment_values = [
                {
                    "source_id": item.source_id,
                    "source": batch.sentiment.source,
                    "kind": "FEAR_GREED",
                    "observed_at": item.observed_at,
                    "available_at": item.available_at,
                    "ingested_at": item.ingested_at,
                    "payload": item.model_dump(mode="json"),
                }
                for item in batch.sentiment.fear_greed
            ]
            if batch.sentiment.global_metrics is not None:
                item = batch.sentiment.global_metrics
                sentiment_values.append(
                    {
                        "source_id": item.source_id,
                        "source": batch.sentiment.source,
                        "kind": "GLOBAL_METRICS",
                        "observed_at": item.observed_at,
                        "available_at": item.available_at,
                        "ingested_at": item.ingested_at,
                        "payload": item.model_dump(mode="json"),
                    }
                )
            if sentiment_values:
                sentiment_statement = insert(SentimentObservationRecord).values(sentiment_values)
                await self.session.execute(
                    sentiment_statement.on_conflict_do_nothing(index_elements=["source_id"])
                )
        await self.session.commit()

    async def store_live(self, update: LiveMarketUpdate) -> None:
        """Persist one queued WebSocket observation without revising frozen evidence."""
        if update.candle is not None:
            candle = update.candle
            model = MarketCandle if candle.is_final else FormingCandleObservation
            statement = insert(model).values(
                source_id=candle.source_id,
                source=update.source,
                network=update.network,
                symbol=candle.symbol,
                interval=candle.interval,
                open_time=candle.open_time,
                close_time=candle.close_time,
                available_at=candle.available_at,
                ingested_at=candle.ingested_at,
                open=candle.open,
                high=candle.high,
                low=candle.low,
                close=candle.close,
                volume=candle.volume,
                trade_count=candle.trade_count,
            )
            await self.session.execute(
                statement.on_conflict_do_nothing(index_elements=["source_id"])
            )
        elif update.context is not None:
            context = update.context
            statement = insert(PerpMarketSnapshot).values(
                source_id=context.source_id,
                source=update.source,
                network=update.network,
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
                statement.on_conflict_do_nothing(index_elements=["source_id"])
            )
        elif update.order_book is not None:
            book = update.order_book
            statement = insert(OrderBookSnapshot).values(
                source_id=book.source_id,
                source=update.source,
                network=update.network,
                symbol=book.symbol,
                observed_at=book.observed_at,
                available_at=book.available_at,
                ingested_at=book.ingested_at,
                bids=[level.model_dump(mode="json") for level in book.bids],
                asks=[level.model_dump(mode="json") for level in book.asks],
            )
            await self.session.execute(
                statement.on_conflict_do_nothing(index_elements=["source_id"])
            )
        await self.session.commit()

    async def latest_quote(self, *, symbol: str, network: str) -> LiveMarketQuote | None:
        """Return the newest non-future context for UI and approval-time reads."""
        row = await self.session.scalar(
            select(PerpMarketSnapshot)
            .where(
                PerpMarketSnapshot.symbol == symbol,
                PerpMarketSnapshot.network == network,
                PerpMarketSnapshot.available_at <= datetime.now(UTC),
            )
            .order_by(PerpMarketSnapshot.available_at.desc())
            .limit(1)
        )
        if row is None:
            return None
        return LiveMarketQuote(
            source=row.source,
            network=row.network,
            symbol=row.symbol,
            observed_at=row.observed_at,
            available_at=row.available_at,
            mark_price=row.mark_price,
            oracle_price=row.oracle_price,
            mid_price=row.mid_price,
            funding_rate=row.funding_rate,
            open_interest=row.open_interest,
        )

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
        # asyncpg caps a statement at 32,767 bound parameters. Thirty days of
        # 15-minute candles exceed that limit, so keep bulk inserts comfortably below it.
        for offset in range(0, len(values), self._INSERT_BATCH_SIZE):
            statement = insert(model).values(values[offset : offset + self._INSERT_BATCH_SIZE])
            await self.session.execute(
                statement.on_conflict_do_nothing(index_elements=["source_id"])
            )

    async def load_as_of(
        self, *, symbol: str, network: str, as_of: AwareDatetime
    ) -> PointInTimeMarketData:
        """Load only data legitimately available at the run clock for preparation."""
        context = await self.session.scalar(
            select(PerpMarketSnapshot)
            .where(
                PerpMarketSnapshot.symbol == symbol,
                PerpMarketSnapshot.network == network,
                PerpMarketSnapshot.available_at <= as_of,
            )
            .order_by(PerpMarketSnapshot.available_at.desc())
            .limit(1)
        )
        book = await self.session.scalar(
            select(OrderBookSnapshot)
            .where(
                OrderBookSnapshot.symbol == symbol,
                OrderBookSnapshot.network == network,
                OrderBookSnapshot.available_at <= as_of,
            )
            .order_by(OrderBookSnapshot.available_at.desc())
            .limit(1)
        )
        candles = (
            await self.session.scalars(
                select(MarketCandle)
                .where(
                    MarketCandle.symbol == symbol,
                    MarketCandle.network == network,
                    MarketCandle.available_at <= as_of,
                    MarketCandle.close_time > as_of - timedelta(days=30),
                )
                .order_by(MarketCandle.open_time)
            )
        ).all()
        forming = await self.session.scalar(
            select(FormingCandleObservation)
            .where(
                FormingCandleObservation.symbol == symbol,
                FormingCandleObservation.network == network,
                FormingCandleObservation.available_at <= as_of,
                FormingCandleObservation.open_time <= as_of,
                FormingCandleObservation.close_time > as_of,
            )
            .order_by(FormingCandleObservation.available_at.desc())
            .limit(1)
        )
        funding = (
            await self.session.scalars(
                select(FundingRateObservation)
                .where(
                    FundingRateObservation.symbol == symbol,
                    FundingRateObservation.network == network,
                    FundingRateObservation.available_at <= as_of,
                    FundingRateObservation.event_time >= as_of - timedelta(days=30),
                )
                .order_by(FundingRateObservation.event_time)
            )
        ).all()
        baseline_target = as_of - timedelta(hours=24)
        baseline_candidates = (
            await self.session.scalars(
                select(PerpMarketSnapshot).where(
                    PerpMarketSnapshot.symbol == symbol,
                    PerpMarketSnapshot.network == network,
                    PerpMarketSnapshot.available_at <= as_of,
                    PerpMarketSnapshot.observed_at >= baseline_target - timedelta(hours=1),
                    PerpMarketSnapshot.observed_at <= baseline_target + timedelta(hours=1),
                )
            )
        ).all()
        baseline = min(
            baseline_candidates,
            key=lambda item: abs(item.observed_at - baseline_target),
            default=None,
        )
        fear_greed_rows = (
            await self.session.scalars(
                select(SentimentObservationRecord)
                .where(
                    SentimentObservationRecord.kind == "FEAR_GREED",
                    SentimentObservationRecord.available_at <= as_of,
                    SentimentObservationRecord.observed_at >= as_of - timedelta(days=8),
                )
                .order_by(SentimentObservationRecord.observed_at.desc())
                .limit(8)
            )
        ).all()
        global_sentiment_row = await self.session.scalar(
            select(SentimentObservationRecord)
            .where(
                SentimentObservationRecord.kind == "GLOBAL_METRICS",
                SentimentObservationRecord.available_at <= as_of,
            )
            .order_by(SentimentObservationRecord.available_at.desc())
            .limit(1)
        )
        return PointInTimeMarketData(
            source="HYPERLIQUID",
            network=network,
            symbol=symbol,
            as_of=as_of,
            candles=tuple(_candle_observation(item, is_final=True) for item in candles),
            forming_candle=(
                _candle_observation(forming, is_final=False) if forming is not None else None
            ),
            funding=tuple(_funding_observation(item) for item in funding),
            context=_context_observation(context) if context is not None else None,
            oi_baseline=_context_observation(baseline) if baseline is not None else None,
            order_book=_book_observation(book) if book is not None else None,
            fear_greed=tuple(
                FearGreedObservation.model_validate(item.payload) for item in fear_greed_rows
            ),
            global_sentiment=(
                GlobalSentimentObservation.model_validate(global_sentiment_row.payload)
                if global_sentiment_row is not None
                else None
            ),
        )


def _candle_observation(
    row: MarketCandle | FormingCandleObservation, *, is_final: bool
) -> CandleObservation:
    return CandleObservation(
        source_id=row.source_id,
        symbol=row.symbol,
        interval=row.interval,
        open_time=row.open_time,
        close_time=row.close_time,
        available_at=row.available_at,
        ingested_at=row.ingested_at,
        open=row.open,
        high=row.high,
        low=row.low,
        close=row.close,
        volume=row.volume,
        trade_count=row.trade_count,
        is_final=is_final,
    )


def _funding_observation(row: FundingRateObservation) -> FundingObservation:
    return FundingObservation(
        source_id=row.source_id,
        symbol=row.symbol,
        event_time=row.event_time,
        available_at=row.available_at,
        ingested_at=row.ingested_at,
        rate=row.rate,
        premium=row.premium,
    )


def _context_observation(row: PerpMarketSnapshot) -> PerpContextObservation:
    return PerpContextObservation(
        source_id=row.source_id,
        symbol=row.symbol,
        observed_at=row.observed_at,
        available_at=row.available_at,
        ingested_at=row.ingested_at,
        mark_price=row.mark_price,
        oracle_price=row.oracle_price,
        mid_price=row.mid_price,
        funding_rate=row.funding_rate,
        open_interest=row.open_interest,
        day_notional_volume=row.day_notional_volume,
    )


def _book_observation(row: OrderBookSnapshot) -> OrderBookObservation:
    return OrderBookObservation(
        source_id=row.source_id,
        symbol=row.symbol,
        observed_at=row.observed_at,
        available_at=row.available_at,
        ingested_at=row.ingested_at,
        bids=tuple(BookLevel.model_validate(level) for level in row.bids),
        asks=tuple(BookLevel.model_validate(level) for level in row.asks),
    )
