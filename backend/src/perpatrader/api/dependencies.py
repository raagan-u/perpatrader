from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from perpatrader.application.copilot import ReadOnlyCopilotService
from perpatrader.application.execution import ApprovalExecutionService
from perpatrader.application.market_data import CollectMarketEvidenceService
from perpatrader.application.pipeline import AgentPipelineService, PipelineBudgetConfig
from perpatrader.application.preparation import PrepareRunService
from perpatrader.application.runs import RunService
from perpatrader.domain.market import LiveMarketReader
from perpatrader.domain.risk import Network
from perpatrader.infrastructure.account_capacity import (
    HyperliquidSizingAccountCapacitySource,
    PaperSizingAccountCapacitySource,
)
from perpatrader.infrastructure.db.copilot_repository import SqlAlchemyCopilotContextReader
from perpatrader.infrastructure.db.execution_repository import SqlAlchemyExecutionStore
from perpatrader.infrastructure.db.mainnet_execution_repository import (
    MainnetReadOnlyExecutionStore,
)
from perpatrader.infrastructure.db.market_repository import SqlAlchemyMarketDataRepository
from perpatrader.infrastructure.db.outcome_repository import SqlAlchemyOutcomeStore
from perpatrader.infrastructure.db.pipeline_repository import SqlAlchemyPipelineStore
from perpatrader.infrastructure.db.preparation_repository import SqlAlchemyRunPreparationWriter
from perpatrader.infrastructure.db.run_repository import SqlAlchemyRunRepository
from perpatrader.infrastructure.db.testnet_execution_repository import (
    SqlAlchemyTestnetExecutionStore,
)


async def get_session(request: Request) -> AsyncIterator[AsyncSession]:
    """Yield one database session to all dependencies in the current request."""
    async for session in request.app.state.database.session():
        yield session


def get_run_service(session: Annotated[AsyncSession, Depends(get_session)]) -> RunService:
    return RunService(SqlAlchemyRunRepository(session))


def get_copilot_service(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> ReadOnlyCopilotService:
    return ReadOnlyCopilotService(
        SqlAlchemyCopilotContextReader(session), request.app.state.model_provider
    )


def get_market_evidence_service(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> CollectMarketEvidenceService:
    return CollectMarketEvidenceService(
        request.app.state.market_source,
        SqlAlchemyMarketDataRepository(session),
        request.app.state.sentiment_source,
    )


def get_live_market_reader(
    session: Annotated[AsyncSession, Depends(get_session)],
) -> LiveMarketReader:
    return SqlAlchemyMarketDataRepository(session)


def get_prepare_run_service(
    session: Annotated[AsyncSession, Depends(get_session)],
) -> PrepareRunService:
    runs = SqlAlchemyRunRepository(session)
    market = SqlAlchemyMarketDataRepository(session)
    return PrepareRunService(runs, market, SqlAlchemyRunPreparationWriter(session))


def get_agent_pipeline_service(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> AgentPipelineService:
    """Compose the pipeline with network-specific capacity and model budgets."""
    network = Network(request.app.state.settings.execution_network)
    account_capacity = (
        HyperliquidSizingAccountCapacitySource(request.app.state.testnet_gateway)
        if network is Network.TESTNET
        else HyperliquidSizingAccountCapacitySource(request.app.state.mainnet_gateway)
        if network is Network.MAINNET
        else PaperSizingAccountCapacitySource(session)
    )
    return AgentPipelineService(
        SqlAlchemyRunRepository(session),
        SqlAlchemyPipelineStore(session, account_capacity),
        request.app.state.model_provider,
        PipelineBudgetConfig(
            maximum_calls=request.app.state.settings.model_maximum_calls,
            maximum_tokens=request.app.state.settings.model_maximum_tokens,
            maximum_cost_usd=request.app.state.settings.model_maximum_cost_usd,
        ),
        alerter=request.app.state.alerter,
        network=network.value,
        outcomes=SqlAlchemyOutcomeStore(session),
    )


def get_execution_service(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> ApprovalExecutionService:
    """Select PAPER or TESTNET storage behind the network-neutral use case."""
    network = Network(request.app.state.settings.execution_network)
    if network is Network.MAINNET:
        return ApprovalExecutionService(
            MainnetReadOnlyExecutionStore(gateway=request.app.state.mainnet_gateway),
            network=Network.MAINNET,
            alerter=request.app.state.alerter,
        )
    if network is Network.TESTNET:
        return ApprovalExecutionService(
            SqlAlchemyTestnetExecutionStore(
                session,
                model_profile=request.app.state.settings.active_model_profile,
                gateway=request.app.state.testnet_gateway,
            ),
            network=Network.TESTNET,
            alerter=request.app.state.alerter,
        )
    return ApprovalExecutionService(
        SqlAlchemyExecutionStore(
            session, model_profile=request.app.state.settings.active_model_profile
        ),
        network=Network.PAPER,
        alerter=request.app.state.alerter,
    )
