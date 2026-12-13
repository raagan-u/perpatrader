import json
from typing import Any

import httpx
import pytest
from pydantic import ValidationError

from perpatrader.application.model_provider import ModelProviderRequestError
from perpatrader.domain.agents import AnalystReport, PipelineDecision, PortfolioReview, RiskReview
from perpatrader.infrastructure.models import OpenRouterStructuredProvider


class FakeResponse:
    def __init__(self, payload: dict[str, Any]) -> None:
        self.payload = payload

    def raise_for_status(self) -> None:
        return None

    def json(self) -> dict[str, Any]:
        return self.payload


class FakeClient:
    def __init__(self, responses: list[FakeResponse]) -> None:
        self.responses = responses
        self.requests: list[dict[str, Any]] = []

    async def __aenter__(self) -> "FakeClient":
        return self

    async def __aexit__(self, *_args: object) -> None:
        return None

    async def post(self, _url: str, **kwargs: Any) -> FakeResponse:
        self.requests.append(kwargs["json"])
        return self.responses.pop(0)


@pytest.mark.asyncio
async def test_openrouter_repairs_invalid_schema_once_and_accounts_for_both_calls(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    invalid = _response("{}", prompt_tokens=10, completion_tokens=2, cost=0.01)
    valid = _response(
        json.dumps(
            {
                "outcome": "NO_TRADE",
                "confidence": 65,
                "summary": "Complete evidence does not show a cost-adjusted edge.",
                "evidence_ids": ["evidence-1"],
                "no_trade_reason": "Expected reward does not cover costs.",
            }
        ),
        prompt_tokens=15,
        completion_tokens=8,
        cost=0.02,
    )
    client = FakeClient([invalid, valid])
    monkeypatch.setattr(
        "perpatrader.infrastructure.models.httpx.AsyncClient", lambda **_kwargs: client
    )
    provider = OpenRouterStructuredProvider(
        api_key="test-key",
        model="test/model",
        base_url="https://openrouter.test/api/v1",
        timeout_seconds=1,
        reasoning_effort="low",
    )

    call = await provider.generate(
        PipelineDecision,
        stage="JUDGE",
        system_prompt="Return the schema.",
        input_payload={"evidence_ids": ["evidence-1"]},
    )

    assert call.output.outcome == "NO_TRADE"
    assert call.attempts == 2
    assert call.input_tokens == 25
    assert call.output_tokens == 10
    assert float(call.cost_usd) == pytest.approx(0.03)
    assert len(client.requests) == 2
    assert client.requests[0]["max_tokens"] == 2_000
    assert client.requests[0]["reasoning"] == {"effort": "low", "exclude": True}
    repair_message = client.requests[1]["messages"][-1]["content"]
    assert "Validation errors" in repair_message


@pytest.mark.asyncio
async def test_openrouter_retries_empty_content_then_returns_typed_output(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    empty = _response(None, prompt_tokens=10, completion_tokens=2, cost=0.01)
    valid = _response(
        json.dumps(
            {
                "outcome": "NO_TRADE",
                "confidence": 65,
                "summary": "No cost-adjusted edge.",
                "evidence_ids": ["evidence-1"],
                "no_trade_reason": "Expected reward does not cover costs.",
            }
        ),
        prompt_tokens=12,
        completion_tokens=8,
        cost=0.02,
    )
    client = FakeClient([empty, valid])
    monkeypatch.setattr(
        "perpatrader.infrastructure.models.httpx.AsyncClient", lambda **_kwargs: client
    )
    provider = OpenRouterStructuredProvider(
        api_key="test-key",
        model="test/model",
        base_url="https://openrouter.test/api/v1",
        timeout_seconds=1,
    )

    call = await provider.generate(
        PipelineDecision,
        stage="JUDGE",
        system_prompt="Return the schema.",
        input_payload={"evidence_ids": ["evidence-1"]},
    )

    assert call.attempts == 2
    assert call.output.outcome == "NO_TRADE"
    assert "reasoning" not in client.requests[0]
    assert client.requests[1]["messages"][-1]["content"].startswith("Return only the JSON")


@pytest.mark.asyncio
async def test_openrouter_reports_repeated_empty_content_as_provider_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = FakeClient(
        [
            _response(None, prompt_tokens=10, completion_tokens=2, cost=0.01),
            _response(None, prompt_tokens=10, completion_tokens=2, cost=0.01),
        ]
    )
    monkeypatch.setattr(
        "perpatrader.infrastructure.models.httpx.AsyncClient", lambda **_kwargs: client
    )
    provider = OpenRouterStructuredProvider(
        api_key="test-key",
        model="test/model",
        base_url="https://openrouter.test/api/v1",
        timeout_seconds=1,
    )

    with pytest.raises(ModelProviderRequestError, match="returned no structured content") as error:
        await provider.generate(
            PipelineDecision,
            stage="JUDGE",
            system_prompt="Return the schema.",
            input_payload={},
        )

    assert error.value.status_code == 502


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "output_type",
    [AnalystReport, PipelineDecision, RiskReview, PortfolioReview],
)
async def test_openrouter_sends_every_property_as_required_in_strict_schema(
    monkeypatch: pytest.MonkeyPatch,
    output_type: type[Any],
) -> None:
    client = FakeClient(
        [
            _response("{}", prompt_tokens=0, completion_tokens=0, cost=0),
            _response("{}", prompt_tokens=0, completion_tokens=0, cost=0),
        ]
    )
    monkeypatch.setattr(
        "perpatrader.infrastructure.models.httpx.AsyncClient", lambda **_kwargs: client
    )
    provider = OpenRouterStructuredProvider(
        api_key="test-key",
        model="test/model",
        base_url="https://openrouter.test/api/v1",
        timeout_seconds=1,
    )

    with pytest.raises(ValidationError):
        await provider.generate(
            output_type,
            stage="TEST_STAGE",
            system_prompt="Return the schema.",
            input_payload={},
        )

    schema = client.requests[0]["response_format"]["json_schema"]["schema"]
    assert schema["required"] == list(schema["properties"])
    assert schema["additionalProperties"] is False


@pytest.mark.asyncio
async def test_openrouter_wraps_rejection_with_safe_provider_detail(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    request = httpx.Request("POST", "https://openrouter.test/api/v1/chat/completions")
    response = httpx.Response(
        400,
        request=request,
        json={"error": {"message": "Invalid strict schema", "metadata": {"raw": "x"}}},
    )

    class RejectingClient(FakeClient):
        async def post(self, _url: str, **kwargs: Any) -> httpx.Response:
            self.requests.append(kwargs["json"])
            return response

    client = RejectingClient([])
    monkeypatch.setattr(
        "perpatrader.infrastructure.models.httpx.AsyncClient", lambda **_kwargs: client
    )
    provider = OpenRouterStructuredProvider(
        api_key="test-key",
        model="test/model",
        base_url="https://openrouter.test/api/v1",
        timeout_seconds=1,
    )

    with pytest.raises(ModelProviderRequestError) as captured:
        await provider.generate(
            PipelineDecision,
            stage="JUDGE",
            system_prompt="Return the schema.",
            input_payload={},
        )

    assert captured.value.status_code == 400
    assert captured.value.detail == "Invalid strict schema"


def _response(
    content: str | None, *, prompt_tokens: int, completion_tokens: int, cost: float
) -> FakeResponse:
    return FakeResponse(
        {
            "model": "test/model",
            "choices": [{"message": {"content": content}}],
            "usage": {
                "prompt_tokens": prompt_tokens,
                "completion_tokens": completion_tokens,
                "cost": cost,
            },
        }
    )
