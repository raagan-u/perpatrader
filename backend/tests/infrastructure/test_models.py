import json
from typing import Any

import pytest

from perpatrader.domain.agents import PipelineDecision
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
    repair_message = client.requests[1]["messages"][-1]["content"]
    assert "Validation errors" in repair_message


def _response(
    content: str, *, prompt_tokens: int, completion_tokens: int, cost: float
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
