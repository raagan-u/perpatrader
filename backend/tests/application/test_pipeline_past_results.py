from datetime import datetime
from typing import Any

import pytest

from perpatrader.application.model_provider import ModelCall
from perpatrader.application.pipeline import AgentPipelineService
from perpatrader.infrastructure.models import DemoStructuredProvider
from tests.application.test_pipeline import CapturingStore, FakeRuns, _run


class PromptCapturingProvider(DemoStructuredProvider):
    def __init__(self) -> None:
        self.portfolio_manager_payload: dict[str, object] | None = None
        self.portfolio_manager_prompt = ""

    async def generate(
        self,
        output_type: type[Any],
        *,
        stage: str,
        system_prompt: str,
        input_payload: dict[str, object],
    ) -> ModelCall[Any]:
        if stage == "PORTFOLIO_MANAGER":
            self.portfolio_manager_payload = input_payload
            self.portfolio_manager_prompt = system_prompt
        return await super().generate(
            output_type, stage=stage, system_prompt=system_prompt, input_payload=input_payload
        )


class StubOutcomes:
    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail
        self.requested: list[str] = []

    async def past_results(self, symbol: str, now: datetime) -> dict[str, object]:
        if self.fail:
            raise RuntimeError("database unavailable")
        self.requested.append(symbol)
        return {"evaluator": "signal_outcome_v1", "scored": 7, "note": "stub"}


@pytest.mark.asyncio
async def test_portfolio_manager_receives_the_scored_decision_record() -> None:
    run, provider, outcomes = _run(), PromptCapturingProvider(), StubOutcomes()
    result = await AgentPipelineService(
        FakeRuns(run), CapturingStore(), provider, outcomes=outcomes
    ).execute(run.id, actor_id="trader")

    assert result is not None and result.portfolio_review is not None
    assert outcomes.requested == ["BTC"]
    assert provider.portfolio_manager_payload is not None
    assert provider.portfolio_manager_payload["past_results"] == {
        "evaluator": "signal_outcome_v1",
        "scored": 7,
        "note": "stub",
    }
    assert "never use it to enlarge" in provider.portfolio_manager_prompt


@pytest.mark.asyncio
async def test_a_failing_outcome_source_never_blocks_the_run_or_invents_a_record() -> None:
    run, provider = _run(), PromptCapturingProvider()
    result = await AgentPipelineService(
        FakeRuns(run), CapturingStore(), provider, outcomes=StubOutcomes(fail=True)
    ).execute(run.id, actor_id="trader")

    assert result is not None and result.portfolio_review is not None
    assert provider.portfolio_manager_payload is not None
    past = provider.portfolio_manager_payload["past_results"]
    assert isinstance(past, dict) and past["scored"] == 0
    assert "do not assume a track record" in str(past["note"])


@pytest.mark.asyncio
async def test_no_outcome_source_is_stated_rather_than_hidden() -> None:
    run, provider = _run(), PromptCapturingProvider()
    await AgentPipelineService(FakeRuns(run), CapturingStore(), provider).execute(
        run.id, actor_id="trader"
    )
    assert provider.portfolio_manager_payload is not None
    assert provider.portfolio_manager_payload["past_results"]["scored"] == 0  # type: ignore[index]
