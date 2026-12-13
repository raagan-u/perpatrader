from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from perpatrader.api.dependencies import get_agent_pipeline_service, get_run_service
from perpatrader.application.model_provider import ModelProviderRequestError
from perpatrader.application.pipeline import PipelineBudgetExceeded
from perpatrader.application.runs import (
    CreateRunCommand,
    RunEventSnapshot,
    RunService,
    RunSnapshot,
)
from perpatrader.config import Settings
from perpatrader.main import create_app

TOKEN = "test-trader-token-123"


class InMemoryRunRepository:
    def __init__(self) -> None:
        self.runs: dict[UUID, RunSnapshot] = {}
        self.events: list[RunEventSnapshot] = []

    async def create(self, command: CreateRunCommand) -> RunSnapshot:
        run_id = uuid4()
        created_at = datetime.now(UTC)
        run = RunSnapshot(
            id=run_id,
            symbol=command.symbol,
            as_of=command.as_of,
            execution_network=command.execution_network,
            analysis_network=command.analysis_network,
            status="PENDING",
            analysis_outcome=None,
            no_decision_reason=None,
            proposal_disposition="NOT_CREATED",
            trader_brief=command.trader_brief,
            config_versions=command.config_versions,
            created_by=command.actor_id,
            created_at=created_at,
        )
        self.runs[run_id] = run
        self.events.append(
            RunEventSnapshot(
                id=len(self.events) + 1,
                run_id=run_id,
                event_type="RUN_CREATED",
                payload={"status": "PENDING"},
                created_at=created_at,
            )
        )
        return run

    async def get(self, run_id: UUID) -> RunSnapshot | None:
        return self.runs.get(run_id)

    async def list(self, *, limit: int) -> tuple[RunSnapshot, ...]:
        return tuple(reversed(tuple(self.runs.values())))[:limit]

    async def list_events(
        self, run_id: UUID, *, after_id: int, limit: int
    ) -> tuple[RunEventSnapshot, ...]:
        return tuple(
            event for event in self.events if event.run_id == run_id and event.id > after_id
        )[:limit]


def build_test_app() -> tuple[FastAPI, InMemoryRunRepository]:
    repository = InMemoryRunRepository()
    application = create_app(
        Settings(
            app_env="test",
            database_url="postgresql+asyncpg://unused:unused@localhost/unused",
            trader_api_token=TOKEN,
        )
    )
    application.dependency_overrides[get_run_service] = lambda: RunService(repository)
    return application, repository


@pytest.mark.asyncio
async def test_run_writes_are_not_open() -> None:
    application, _repository = build_test_app()
    async with AsyncClient(
        transport=ASGITransport(app=application), base_url="http://test"
    ) as client:
        response = await client.post("/api/v1/runs", json={"symbol": "BTC"})

    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"


@pytest.mark.asyncio
async def test_create_and_read_run_with_trader_capability() -> None:
    application, _repository = build_test_app()
    headers = {"Authorization": f"Bearer {TOKEN}"}
    async with AsyncClient(
        transport=ASGITransport(app=application), base_url="http://test"
    ) as client:
        created = await client.post(
            "/api/v1/runs",
            headers=headers,
            json={"symbol": "eth", "trader_brief": {"hunch": "Watch funding."}},
        )
        fetched = await client.get(f"/api/v1/runs/{created.json()['id']}", headers=headers)

    assert created.status_code == 201
    assert created.json()["symbol"] == "ETH"
    assert created.json()["execution_network"] == "PAPER"
    assert created.json()["created_by"] == "default-trader"
    assert fetched.json() == created.json()


@pytest.mark.asyncio
async def test_sse_replays_durable_events_after_cursor() -> None:
    application, _repository = build_test_app()
    headers = {"Authorization": f"Bearer {TOKEN}"}
    async with AsyncClient(
        transport=ASGITransport(app=application), base_url="http://test"
    ) as client:
        created = await client.post("/api/v1/runs", headers=headers, json={"symbol": "SOL"})
        stream = await client.get(
            f"/api/v1/runs/{created.json()['id']}/events?follow=false", headers=headers
        )
        replay_after_event = await client.get(
            f"/api/v1/runs/{created.json()['id']}/events?follow=false",
            headers={**headers, "Last-Event-ID": "1"},
        )

    assert stream.status_code == 200
    assert stream.headers["content-type"].startswith("text/event-stream")
    assert "id: 1\nevent: RUN_CREATED\n" in stream.text
    assert replay_after_event.text == ""


@pytest.mark.asyncio
async def test_analyze_maps_provider_rejection_without_losing_cors_headers() -> None:
    application, _repository = build_test_app()

    class RejectingPipeline:
        async def execute(self, _run_id: UUID, *, actor_id: str) -> None:
            del actor_id
            raise ModelProviderRequestError(status_code=400, detail="Invalid strict schema")

    application.dependency_overrides[get_agent_pipeline_service] = lambda: RejectingPipeline()
    headers = {
        "Authorization": f"Bearer {TOKEN}",
        "Origin": "http://localhost:3000",
    }
    async with AsyncClient(
        transport=ASGITransport(app=application), base_url="http://test"
    ) as client:
        response = await client.post(f"/api/v1/runs/{uuid4()}/analyze", headers=headers)

    assert response.status_code == 502
    assert response.headers["access-control-allow-origin"] == "http://localhost:3000"
    assert response.json()["detail"] == {
        "message": "The configured model provider rejected the analysis request.",
        "provider_status": 400,
        "provider_detail": "Invalid strict schema",
    }


@pytest.mark.asyncio
async def test_analyze_reports_persisted_budget_exhaustion_without_server_error() -> None:
    application, _repository = build_test_app()

    class ExhaustedPipeline:
        async def execute(self, _run_id: UUID, *, actor_id: str) -> None:
            del actor_id
            raise PipelineBudgetExceeded("model token budget exhausted")

    application.dependency_overrides[get_agent_pipeline_service] = lambda: ExhaustedPipeline()
    run_id = uuid4()
    headers = {
        "Authorization": f"Bearer {TOKEN}",
        "Origin": "http://localhost:3000",
    }
    async with AsyncClient(
        transport=ASGITransport(app=application), base_url="http://test"
    ) as client:
        response = await client.post(f"/api/v1/runs/{run_id}/analyze", headers=headers)

    assert response.status_code == 409
    assert response.headers["access-control-allow-origin"] == "http://localhost:3000"
    assert response.json()["detail"] == {
        "message": "The analysis stopped at its configured model budget.",
        "code": "ANALYSIS_BUDGET_EXHAUSTED",
        "run_id": str(run_id),
    }
