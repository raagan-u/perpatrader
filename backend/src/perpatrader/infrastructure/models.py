import json
from time import monotonic
from typing import Any, cast

import httpx

from perpatrader.application.model_provider import ModelCall, OutputT


class OpenRouterStructuredProvider:
    """Small OpenRouter boundary using strict JSON Schema plus local validation."""

    def __init__(self, *, api_key: str, model: str, base_url: str, timeout_seconds: float) -> None:
        self.api_key = api_key
        self.model = model
        self.base_url = base_url.rstrip("/")
        self.timeout_seconds = timeout_seconds

    async def generate(
        self,
        output_type: type[OutputT],
        *,
        stage: str,
        system_prompt: str,
        input_payload: dict[str, object],
    ) -> ModelCall[OutputT]:
        started = monotonic()
        schema = output_type.model_json_schema()
        body = {
            "model": self.model,
            "temperature": 0,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": json.dumps(input_payload, separators=(",", ":"))},
            ],
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": stage.lower(), "strict": True, "schema": schema},
            },
            "provider": {"require_parameters": True},
        }
        async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
            response = await client.post(
                f"{self.base_url}/chat/completions",
                headers={"Authorization": f"Bearer {self.api_key}"},
                json=body,
            )
            response.raise_for_status()
        payload = cast(dict[str, Any], response.json())
        content = payload["choices"][0]["message"]["content"]
        output = output_type.model_validate_json(content)
        usage = payload.get("usage", {})
        return ModelCall(
            output=output,
            model=str(payload.get("model", self.model)),
            latency_ms=int((monotonic() - started) * 1_000),
            input_tokens=int(usage.get("prompt_tokens", 0)),
            output_tokens=int(usage.get("completion_tokens", 0)),
            cost_usd=str(usage.get("cost", "0")),
        )


class DemoStructuredProvider:
    """Deterministic local provider. It is visibly labelled and never impersonates a live LLM."""

    model = "demo/deterministic-v1"

    async def generate(
        self,
        output_type: type[OutputT],
        *,
        stage: str,
        system_prompt: str,
        input_payload: dict[str, object],
    ) -> ModelCall[OutputT]:
        del system_prompt
        output = output_type.model_validate(self._output(stage, input_payload))
        return ModelCall(output=output, model=self.model, latency_ms=1)

    @staticmethod
    def _output(stage: str, payload: dict[str, object]) -> dict[str, object]:
        evidence_ids = cast(list[str], payload.get("evidence_ids", []))
        direction = str(payload.get("direction", "LONG"))
        if stage.endswith("ANALYST"):
            role = stage
            stance = 35 if direction == "LONG" else -35
            if stage == "SENTIMENT_ANALYST":
                stance = 0
            return {
                "role": role,
                "stance": stance,
                "confidence": 60,
                "summary": (
                    f"{role.replace('_', ' ').title()} sees a {direction.lower()} bias "
                    "in the supplied point-in-time evidence."
                ),
                "evidence_ids": evidence_ids,
                "risks": ["Demo provider: replace with an OpenRouter model for a live assessment."],
            }
        if stage in {"BULL_RESEARCHER", "BEAR_RESEARCHER"}:
            bull = stage == "BULL_RESEARCHER"
            return {
                "role": stage,
                "side": "BULL" if bull else "BEAR",
                "strength": 68 if (bull == (direction == "LONG")) else 46,
                "thesis": "Momentum and positioning support upside."
                if bull
                else "Crowding and reversal risk support downside.",
                "evidence_ids": evidence_ids,
                "rebuttal": "The opposing case remains possible; invalidate at the proposed stop.",
            }
        if stage == "JUDGE":
            return {
                "outcome": direction,
                "confidence": 64,
                "summary": (
                    "The stronger debate case aligns with the deterministic market bias; "
                    "proceed only through human approval and the risk gate."
                ),
                "evidence_ids": evidence_ids,
                "no_trade_reason": None,
            }
        if stage == "PORTFOLIO_MANAGER":
            requested = str(payload.get("requested_notional", "1000"))
            return {
                "action": "APPROVE",
                "approved_notional": requested,
                "rationale": "Candidate size is within the desk's conservative paper limit.",
            }
        raise ValueError(f"unsupported demo stage: {stage}")
