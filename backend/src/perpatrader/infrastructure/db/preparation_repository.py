from datetime import datetime
from typing import Any
from uuid import NAMESPACE_URL, UUID, uuid5

from sqlalchemy import delete
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from perpatrader.application.preparation import RunPreparationSnapshot
from perpatrader.application.runs import RunSnapshot
from perpatrader.domain.decisions import AnalysisOutcome, ReadinessReport
from perpatrader.domain.features import (
    CandleTrendFeature,
    CrowdingFeature,
    SentimentFeature,
    VolatilityFeature,
)
from perpatrader.domain.market import PointInTimeMarketData
from perpatrader.infrastructure.db.models import (
    AnalysisRun,
    AuditEvent,
    EvidenceItem,
    ReadinessCheckRecord,
    RunEvent,
    RunFeatureRecord,
)


class SqlAlchemyRunPreparationWriter:
    """Atomically freeze run evidence, readiness, features, event, and audit."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def persist(
        self,
        *,
        run: RunSnapshot,
        market: PointInTimeMarketData,
        readiness: ReadinessReport,
        crowding: CrowdingFeature | None,
        volatility: VolatilityFeature,
        trend: CandleTrendFeature,
        sentiment: SentimentFeature,
        actor_id: str,
    ) -> RunPreparationSnapshot:
        """Called by preparation; return the durable snapshot shown by the Run UI."""
        run_record = await self.session.get(AnalysisRun, run.id, with_for_update=True)
        if run_record is None:
            raise LookupError(f"run {run.id} disappeared during preparation")

        evidence = _evidence_records(run.id, market, readiness)
        for record in evidence:
            await self.session.merge(record)

        await self.session.execute(
            delete(ReadinessCheckRecord).where(ReadinessCheckRecord.run_id == run.id)
        )
        self.session.add_all(
            ReadinessCheckRecord(
                run_id=run.id,
                name=check.name,
                critical=check.critical,
                passed=check.passed,
                reason=check.reason.value,
                age_seconds=check.age_seconds,
                source_id=check.source_id,
            )
            for check in readiness.checks
        )

        if crowding is not None:
            feature_id = _stable_id(run.id, "feature", crowding.version)
            statement = insert(RunFeatureRecord).values(
                id=feature_id,
                run_id=run.id,
                name="crowding_score",
                version=crowding.version,
                status=crowding.status.value,
                value=crowding.model_dump(mode="json"),
            )
            await self.session.execute(
                statement.on_conflict_do_update(
                    constraint="uq_run_features_run_name_version",
                    set_={
                        "status": crowding.status.value,
                        "value": crowding.model_dump(mode="json"),
                    },
                )
            )

        volatility_statement = insert(RunFeatureRecord).values(
            id=_stable_id(run.id, "feature", volatility.version),
            run_id=run.id,
            name="atr_volatility",
            version=volatility.version,
            status=volatility.status.value,
            value=volatility.model_dump(mode="json"),
        )
        await self.session.execute(
            volatility_statement.on_conflict_do_update(
                constraint="uq_run_features_run_name_version",
                set_={
                    "status": volatility.status.value,
                    "value": volatility.model_dump(mode="json"),
                },
            )
        )

        trend_statement = insert(RunFeatureRecord).values(
            id=_stable_id(run.id, "feature", trend.version),
            run_id=run.id,
            name="candle_trend",
            version=trend.version,
            status=trend.status.value,
            value=trend.model_dump(mode="json"),
        )
        await self.session.execute(
            trend_statement.on_conflict_do_update(
                constraint="uq_run_features_run_name_version",
                set_={
                    "status": trend.status.value,
                    "value": trend.model_dump(mode="json"),
                },
            )
        )

        sentiment_statement = insert(RunFeatureRecord).values(
            id=_stable_id(run.id, "feature", sentiment.version),
            run_id=run.id,
            name="sentiment_context",
            version=sentiment.version,
            status=sentiment.status.value,
            value=sentiment.model_dump(mode="json"),
        )
        await self.session.execute(
            sentiment_statement.on_conflict_do_update(
                constraint="uq_run_features_run_name_version",
                set_={
                    "status": sentiment.status.value,
                    "value": sentiment.model_dump(mode="json"),
                },
            )
        )

        if readiness.ready:
            run_record.status = "EVIDENCE_READY"
            run_record.analysis_outcome = None
            run_record.no_decision_reason = None
        else:
            run_record.status = "NO_DECISION"
            run_record.analysis_outcome = AnalysisOutcome.NO_DECISION.value
            run_record.no_decision_reason = (
                readiness.no_decision_reason.value if readiness.no_decision_reason else None
            )

        payload: dict[str, Any] = {
            "status": run_record.status,
            "readiness": readiness.model_dump(mode="json"),
            "crowding_status": crowding.status.value if crowding else None,
            "volatility_status": volatility.status.value,
            "trend_status": trend.status.value,
            "sentiment_status": sentiment.status.value,
            "evidence_ids": [str(item.id) for item in evidence],
        }
        self.session.add_all(
            [
                RunEvent(run_id=run.id, event_type="RUN_PREPARED", payload=payload),
                AuditEvent(
                    actor_id=actor_id,
                    action="RUN_PREPARED",
                    resource_type="analysis_run",
                    resource_id=str(run.id),
                    payload=payload,
                ),
            ]
        )
        await self.session.commit()
        return RunPreparationSnapshot(
            run_id=run.id,
            as_of=run.as_of,
            status=run_record.status,
            readiness=readiness,
            crowding=crowding,
            volatility=volatility,
            trend=trend,
            sentiment=sentiment,
            evidence_ids=tuple(item.id for item in evidence),
        )


def _evidence_records(
    run_id: UUID,
    market: PointInTimeMarketData,
    readiness: ReadinessReport,
) -> tuple[EvidenceItem, ...]:
    failed_sources = {check.source_id for check in readiness.checks if not check.passed}
    records: list[EvidenceItem] = []
    if market.candles:
        latest = market.candles[-1]
        records.append(
            _record(
                run_id,
                kind="COMPLETED_CANDLES",
                source_id=f"{market.source.lower()}:{market.network.lower()}:candles:{market.symbol}",
                event_time=latest.close_time,
                available_at=latest.available_at,
                ingested_at=max(item.ingested_at for item in market.candles),
                is_stale=latest.source_id in failed_sources,
                payload={
                    "interval": latest.interval,
                    "count": len(market.candles),
                    "source_ids": [item.source_id for item in market.candles],
                },
            )
        )
    if market.forming_candle is not None:
        forming_item = market.forming_candle
        records.append(
            _record(
                run_id,
                kind="FORMING_CANDLE",
                source_id=forming_item.source_id,
                event_time=forming_item.open_time,
                available_at=forming_item.available_at,
                ingested_at=forming_item.ingested_at,
                is_stale=forming_item.source_id in failed_sources,
                payload=forming_item.model_dump(mode="json"),
            )
        )
    if market.funding:
        latest_funding = market.funding[-1]
        records.append(
            _record(
                run_id,
                kind="FUNDING_HISTORY",
                source_id=f"{market.source.lower()}:{market.network.lower()}:funding:{market.symbol}",
                event_time=latest_funding.event_time,
                available_at=latest_funding.available_at,
                ingested_at=max(item.ingested_at for item in market.funding),
                is_stale=False,
                payload={
                    "count": len(market.funding),
                    "source_ids": [item.source_id for item in market.funding],
                },
            )
        )
    if market.context is not None:
        context_item = market.context
        records.append(
            _record(
                run_id,
                kind="PERP_CONTEXT",
                source_id=context_item.source_id,
                event_time=context_item.observed_at,
                available_at=context_item.available_at,
                ingested_at=context_item.ingested_at,
                is_stale=context_item.source_id in failed_sources,
                payload=context_item.model_dump(mode="json"),
            )
        )
    if market.oi_baseline is not None:
        baseline_item = market.oi_baseline
        records.append(
            _record(
                run_id,
                kind="OI_BASELINE_24H",
                source_id=baseline_item.source_id,
                event_time=baseline_item.observed_at,
                available_at=baseline_item.available_at,
                ingested_at=baseline_item.ingested_at,
                is_stale=False,
                payload=baseline_item.model_dump(mode="json"),
            )
        )
    if market.order_book is not None:
        book_item = market.order_book
        records.append(
            _record(
                run_id,
                kind="ORDER_BOOK",
                source_id=book_item.source_id,
                event_time=book_item.observed_at,
                available_at=book_item.available_at,
                ingested_at=book_item.ingested_at,
                is_stale=book_item.source_id in failed_sources,
                payload=book_item.model_dump(mode="json"),
            )
        )
    if market.fear_greed:
        latest_fear = market.fear_greed[0]
        records.append(
            _record(
                run_id,
                kind="FEAR_GREED",
                source_id=latest_fear.source_id,
                event_time=latest_fear.observed_at,
                available_at=latest_fear.available_at,
                ingested_at=latest_fear.ingested_at,
                is_stale=latest_fear.source_id in failed_sources,
                payload={
                    "history": [item.model_dump(mode="json") for item in market.fear_greed]
                },
            )
        )
    if market.global_sentiment is not None:
        global_item = market.global_sentiment
        records.append(
            _record(
                run_id,
                kind="GLOBAL_SENTIMENT",
                source_id=global_item.source_id,
                event_time=global_item.observed_at,
                available_at=global_item.available_at,
                ingested_at=global_item.ingested_at,
                is_stale=global_item.source_id in failed_sources,
                payload=global_item.model_dump(mode="json"),
            )
        )
    return tuple(records)


def _record(
    run_id: UUID,
    *,
    kind: str,
    source_id: str,
    event_time: datetime,
    available_at: datetime,
    ingested_at: datetime,
    is_stale: bool,
    payload: dict[str, Any],
) -> EvidenceItem:
    return EvidenceItem(
        id=_stable_id(run_id, "evidence", kind),
        run_id=run_id,
        kind=kind,
        source="HYPERLIQUID",
        source_id=source_id,
        event_time=event_time,
        available_at=available_at,
        ingested_at=ingested_at,
        is_stale=is_stale,
        payload=payload,
    )


def _stable_id(run_id: UUID, category: str, name: str) -> UUID:
    return uuid5(NAMESPACE_URL, f"perpatrader:{run_id}:{category}:{name}")
