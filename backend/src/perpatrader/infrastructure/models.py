import json
import logging
from time import monotonic
from typing import Any, cast

import httpx
from pydantic import ValidationError

from perpatrader.application.model_provider import ModelCall, ModelProviderRequestError, OutputT

logger = logging.getLogger(__name__)


def _strict_json_schema(value: object) -> object:
    """Normalize Pydantic JSON Schema for strict structured-output providers."""
    if isinstance(value, list):
        return [_strict_json_schema(item) for item in value]
    if not isinstance(value, dict):
        return value

    normalized = {key: _strict_json_schema(item) for key, item in value.items()}
    properties = normalized.get("properties")
    if isinstance(properties, dict):
        normalized["required"] = list(properties)
        normalized["additionalProperties"] = False
    return normalized


def _provider_error_detail(response: httpx.Response) -> str:
    """Extract a bounded provider message while excluding headers and request content."""
    try:
        payload = response.json()
    except ValueError:
        return "OpenRouter rejected the model request"
    if not isinstance(payload, dict):
        return "OpenRouter rejected the model request"
    error = payload.get("error")
    if isinstance(error, dict):
        message = error.get("message")
        if isinstance(message, str):
            return message[:500]
    return "OpenRouter rejected the model request"


class OpenRouterStructuredProvider:
    """Small OpenRouter boundary using strict JSON Schema plus local validation."""

    def __init__(
        self,
        *,
        api_key: str,
        model: str,
        base_url: str,
        timeout_seconds: float,
        max_output_tokens: int = 2_000,
        reasoning_effort: str | None = None,
        role_models: dict[str, str] | None = None,
    ) -> None:
        self.api_key = api_key
        self.model = model
        self.base_url = base_url.rstrip("/")
        self.timeout_seconds = timeout_seconds
        self.max_output_tokens = max_output_tokens
        self.reasoning_effort = reasoning_effort
        self.role_models = role_models or {}

    async def generate(
        self,
        output_type: type[OutputT],
        *,
        stage: str,
        system_prompt: str,
        input_payload: dict[str, object],
    ) -> ModelCall[OutputT]:
        started = monotonic()
        schema = _strict_json_schema(output_type.model_json_schema())
        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": json.dumps(input_payload, separators=(",", ":"))},
        ]
        selected_model = self.role_models.get(stage, self.model)
        body = {
            "model": selected_model,
            "temperature": 0,
            "max_tokens": self.max_output_tokens,
            "messages": messages,
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": stage.lower(), "strict": True, "schema": schema},
            },
            "provider": {"require_parameters": True},
        }
        if self.reasoning_effort is not None:
            body["reasoning"] = {"effort": self.reasoning_effort, "exclude": True}
        total_input_tokens = 0
        total_output_tokens = 0
        total_cost = 0.0
        last_validation_error: ValidationError | None = None
        async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
            for attempt in range(1, 3):
                response = await client.post(
                    f"{self.base_url}/chat/completions",
                    headers={"Authorization": f"Bearer {self.api_key}"},
                    json=body,
                )
                try:
                    response.raise_for_status()
                except httpx.HTTPStatusError as exc:
                    detail = _provider_error_detail(response)
                    logger.warning(
                        "openrouter_request_rejected",
                        extra={
                            "event": "openrouter_request_rejected",
                            "stage": stage,
                            "model": selected_model,
                            "provider_status": response.status_code,
                            "provider_detail": detail,
                        },
                    )
                    raise ModelProviderRequestError(
                        status_code=response.status_code,
                        detail=detail,
                    ) from exc
                payload = cast(dict[str, Any], response.json())
                choice = payload["choices"][0]
                content = choice["message"].get("content")
                usage = payload.get("usage", {})
                total_input_tokens += int(usage.get("prompt_tokens", 0))
                total_output_tokens += int(usage.get("completion_tokens", 0))
                total_cost += float(usage.get("cost", 0) or 0)
                completion_details = usage.get("completion_tokens_details", {})
                reasoning_tokens = (
                    int(completion_details.get("reasoning_tokens", 0))
                    if isinstance(completion_details, dict)
                    else 0
                )
                logger.info(
                    "openrouter_call_completed",
                    extra={
                        "event": "openrouter_call_completed",
                        "stage": stage,
                        "model": str(payload.get("model", selected_model)),
                        "attempt": attempt,
                        "input_tokens": int(usage.get("prompt_tokens", 0)),
                        "output_tokens": int(usage.get("completion_tokens", 0)),
                        "reasoning_tokens": reasoning_tokens,
                        "max_output_tokens": self.max_output_tokens,
                    },
                )
                if not isinstance(content, str) or not content.strip():
                    actual_model = str(payload.get("model", selected_model))
                    finish_reason = str(choice.get("finish_reason", "unknown"))[:80]
                    logger.warning(
                        "openrouter_empty_structured_response",
                        extra={
                            "event": "openrouter_empty_structured_response",
                            "stage": stage,
                            "model": actual_model,
                            "attempt": attempt,
                            "finish_reason": finish_reason,
                        },
                    )
                    if attempt == 2:
                        raise ModelProviderRequestError(
                            status_code=502,
                            detail=(
                                f"{actual_model} returned no structured content "
                                f"(finish_reason={finish_reason})"
                            ),
                        )
                    messages.append(
                        {
                            "role": "user",
                            "content": (
                                "Return only the JSON object required by the supplied schema."
                            ),
                        }
                    )
                    continue
                try:
                    output = output_type.model_validate_json(content)
                except ValidationError as exc:
                    last_validation_error = exc
                    if attempt == 2:
                        raise
                    messages.extend(
                        (
                            {"role": "assistant", "content": content},
                            {
                                "role": "user",
                                "content": (
                                    "Repair only the JSON to satisfy the schema. "
                                    "Validation errors: "
                                    f"{exc.errors(include_url=False)}"
                                ),
                            },
                        )
                    )
                    continue
                return ModelCall(
                    output=output,
                    model=str(payload.get("model", selected_model)),
                    latency_ms=int((monotonic() - started) * 1_000),
                    input_tokens=total_input_tokens,
                    output_tokens=total_output_tokens,
                    cost_usd=str(total_cost),
                    attempts=attempt,
                )
        assert last_validation_error is not None
        raise last_validation_error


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
        if stage == "COPILOT":
            sources = cast(dict[str, dict[str, object]], payload.get("sources", {}))
            question = str(payload.get("question", "")).lower()
            candle_ids = [key for key in sources if key.startswith("candles:")]
            if candle_ids:
                source_ids = candle_ids[:1]
                candle = cast(dict[str, object], sources[source_ids[0]].get("data", {}))
                answer = (
                    f"{candle.get('symbol')} moved {candle.get('direction')} "
                    f"{candle.get('change_percent')}% from {candle.get('open')} to "
                    f"{candle.get('close')}. The completed-candle range was "
                    f"{candle.get('low')}–{candle.get('high')} across "
                    f"{candle.get('candle_count')} {candle.get('interval')} candles."
                )
            elif "order" in question:
                source_ids = ["desk:orders"]
                answer = "Open-order details are available in the cited desk snapshot."
            elif any(word in question for word in ("position", "exposure", "funding")):
                source_ids = ["desk:positions", "desk:account"]
                answer = (
                    "Position, exposure, and account details are available in the cited desk "
                    "snapshots."
                )
            elif any(word in question for word in ("fresh", "stale", "feed", "market")):
                source_ids = ["market:feed"]
                answer = (
                    "Live feed health and the latest available market observations are cited below."
                )
                source_ids.extend(
                    key for key in sources if key.startswith("market:") and key != "market:feed"
                )
            elif any(word in question for word in ("risk", "limit")):
                source_ids = ["risk:limits"]
                answer = (
                    "The deterministic desk limits are available in the cited risk configuration."
                )
            else:
                run_ids = [key for key in sources if key.startswith("run:")]
                source_ids = run_ids[:1]
                answer = (
                    "The latest persisted run is cited below. Configure an OpenRouter key for a "
                    "natural-language synthesis of its decision."
                )
            return {
                "answer": answer,
                "citation_ids": [key for key in source_ids[:8] if key in sources],
                "limitations": [
                    "Deterministic demo mode summarizes source availability; it does not "
                    "interpret it."
                ],
            }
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
                "unresolved_disagreements": ["Demo agents disagree on reversal timing."],
                "invalidation_conditions": ["Price reaches the deterministic stop."],
            }
        if stage in {"RISK_ADVOCATE", "RISK_SKEPTIC"}:
            skeptic = stage == "RISK_SKEPTIC"
            return {
                "role": stage,
                "verdict": "OBJECT" if skeptic else "SUPPORT",
                "risk_score": 58 if skeptic else 35,
                "maximum_notional": "4000" if skeptic else None,
                "summary": "Crowding and reversal timing can invalidate the proposal."
                if skeptic
                else "The deterministic stop and bounded loss budget support the proposal.",
                "conditions": ["Keep the venue-hosted stop active."],
                "evidence_ids": evidence_ids,
            }
        if stage == "PORTFOLIO_MANAGER":
            requested = str(payload.get("requested_notional", "1000"))
            return {
                "action": "APPROVE",
                "approved_notional": requested,
                "rationale": "Candidate size is within the desk's conservative paper limit.",
                "conditions": ["Risk gate and human approval remain mandatory."],
            }
        raise ValueError(f"unsupported demo stage: {stage}")
