from decimal import Decimal
from functools import lru_cache

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_env: str = "development"
    database_url: str = "postgresql+asyncpg://perpatrader:perpatrader@localhost:5432/perpatrader"
    execution_network: str = "paper"
    model_profile: str = "demo"
    openrouter_api_key: str | None = None
    openrouter_model: str = "openai/gpt-4o-mini"
    openrouter_role_models: dict[str, str] = Field(default_factory=dict)
    openrouter_base_url: str = "https://openrouter.ai/api/v1"
    model_timeout_seconds: float = Field(default=30.0, gt=0, le=120)
    model_maximum_calls: int = Field(default=10, ge=1, le=30)
    model_maximum_tokens: int = Field(default=100_000, ge=1)
    model_maximum_cost_usd: Decimal = Field(default=Decimal("1.00"), ge=0)
    trader_api_token: str = Field(default="dev-trader-token", min_length=16)
    hyperliquid_api_url: str = "https://api.hyperliquid.xyz"
    hyperliquid_timeout_seconds: float = Field(default=10.0, gt=0, le=60)

    @model_validator(mode="after")
    def reject_development_token_in_production(self) -> "Settings":
        if self.app_env.lower() == "production" and self.trader_api_token == "dev-trader-token":
            raise ValueError("production requires an explicit TRADER_API_TOKEN")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
