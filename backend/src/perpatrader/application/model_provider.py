from typing import Generic, Protocol, TypeVar

from pydantic import BaseModel

OutputT = TypeVar("OutputT", bound=BaseModel)


class ModelCall(Generic[OutputT]):  # noqa: UP046 - exported TypeVar is shared by provider ports
    def __init__(
        self,
        *,
        output: OutputT,
        model: str,
        latency_ms: int,
        input_tokens: int = 0,
        output_tokens: int = 0,
        cost_usd: str = "0",
        attempts: int = 1,
    ) -> None:
        self.output = output
        self.model = model
        self.latency_ms = latency_ms
        self.input_tokens = input_tokens
        self.output_tokens = output_tokens
        self.cost_usd = cost_usd
        self.attempts = attempts


class ModelProviderRequestError(RuntimeError):
    """Report an upstream model-provider rejection without exposing request secrets."""

    def __init__(self, *, status_code: int, detail: str) -> None:
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


class StructuredModelProvider(Protocol):
    async def generate(
        self,
        output_type: type[OutputT],
        *,
        stage: str,
        system_prompt: str,
        input_payload: dict[str, object],
    ) -> ModelCall[OutputT]: ...
