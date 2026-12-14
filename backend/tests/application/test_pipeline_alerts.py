from typing import Any
from uuid import UUID

import pytest
from pydantic import BaseModel, ValidationError

from perpatrader.application.alerts import AlertKind
from perpatrader.application.model_provider import ModelCall, ModelProviderRequestError
from perpatrader.application.pipeline import (
    AgentPipelineService,
    PipelineBudgetExceeded,
    describe_pipeline_failure,
)
from perpatrader.domain.agents import AgentRole
from perpatrader.domain.decisions import NoDecisionReason
from perpatrader.infrastructure.models import DemoStructuredProvider
from tests.application.test_pipeline import CapturingStore, FakeRuns, _run

RUN_ID = UUID("4eed5e6f-3f4d-4f56-a252-8784c7a4c3e7")


def _validation_error() -> ValidationError:
    class Shape(BaseModel):
        value: int

    try:
        Shape.model_validate({"value": "not a number"})
    except ValidationError as exc:
        return exc
    raise AssertionError("expected a validation error")


def _describe(exc: Exception, stage: AgentRole = AgentRole.MARKET_ANALYST) -> str:
    return describe_pipeline_failure(
        exc,
        symbol="BTC",
        run_id=RUN_ID,
        stage=stage,
        model="openai/gpt-4o-mini",
        reason=NoDecisionReason.ANALYSIS_PIPELINE_FAILED,
    )


def test_credit_exhaustion_alert_names_the_cause_and_the_fix() -> None:
    message = _describe(
        ModelProviderRequestError(
            status_code=402, detail="This request would exceed your available credits"
        )
    )
    assert message.startswith("BTC analysis #4eed5e6f failed at the analyst stage on ")
    assert "credits exhausted (add credits) (HTTP 402)" in message
    assert "no order was sent" in message
    assert ".." not in message


def test_other_failures_are_described_in_plain_words() -> None:
    assert "rate limited" in _describe(ModelProviderRequestError(status_code=429, detail="slow"))
    assert "per-run model budget" in _describe(PipelineBudgetExceeded("calls"))
    skeptic = _describe(_validation_error(), AgentRole.RISK_SKEPTIC)
    assert "schema validation" in skeptic
    assert "at Risk Skeptic" in skeptic
    assert "ValueError: bad thing" in _describe(ValueError("bad thing"))


def test_alert_stays_short_for_huge_provider_bodies() -> None:
    huge = ModelProviderRequestError(status_code=502, detail="<html>" + "x" * 5_000)
    assert len(_describe(huge)) < 400


def test_a_kept_market_judgment_is_stated_when_only_the_proposal_failed() -> None:
    message = describe_pipeline_failure(
        ValueError("pm"),
        symbol="ETH",
        run_id=RUN_ID,
        stage=AgentRole.PORTFOLIO_MANAGER,
        model="m",
        reason=None,
    )
    assert "The market judgment was kept" in message


class RecordingAlerter:
    def __init__(self) -> None:
        self.sent: list[tuple[AlertKind, str, str]] = []

    async def send(self, kind: AlertKind, *, network: str, message: str) -> None:
        self.sent.append((kind, network, message))


class CreditlessProvider(DemoStructuredProvider):
    async def generate(
        self,
        output_type: type[Any],
        *,
        stage: str,
        system_prompt: str,
        input_payload: dict[str, object],
    ) -> ModelCall[Any]:
        raise ModelProviderRequestError(status_code=402, detail="out of credits")


@pytest.mark.asyncio
async def test_pipeline_failure_sends_one_meaningful_alert_with_symbol_and_model() -> None:
    run = _run()
    alerter = RecordingAlerter()
    service = AgentPipelineService(
        FakeRuns(run), CapturingStore(), CreditlessProvider(), alerter=alerter, network="TESTNET"
    )
    with pytest.raises(ModelProviderRequestError):
        await service.execute(run.id, actor_id="trader")
    assert len(alerter.sent) == 1
    kind, network, message = alerter.sent[0]
    assert (kind, network) == (AlertKind.PIPELINE_FAILURE, "TESTNET")
    assert message.startswith(f"BTC analysis #{str(run.id)[:8]} failed at the analyst stage on ")
    assert "HTTP 402" in message and "out of credits" in message
