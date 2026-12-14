from decimal import Decimal
from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Validated process configuration consumed only by the composition/API edges."""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_env: str = "development"
    log_level: str = "INFO"
    database_url: str = "postgresql+asyncpg://perpatrader:perpatrader@localhost:5432/perpatrader"
    execution_network: str = "paper"
    # approval: a person approves each order. auto: proposals go straight to the same gate.
    approval_mode: Literal["approval", "auto"] = "approval"
    model_profile: str = "demo"
    openrouter_api_key: str | None = None
    openrouter_model: str = "openai/gpt-4o-mini"
    openrouter_role_models: dict[str, str] = Field(default_factory=dict)
    openrouter_base_url: str = "https://openrouter.ai/api/v1"
    openrouter_reasoning_effort: Literal["minimal", "low", "medium", "high"] | None = None
    model_timeout_seconds: float = Field(default=30.0, gt=0, le=120)
    model_maximum_output_tokens: int = Field(default=2_000, ge=256, le=32_768)
    model_maximum_calls: int = Field(default=10, ge=1, le=30)
    model_maximum_tokens: int = Field(default=100_000, ge=1)
    model_maximum_cost_usd: Decimal = Field(default=Decimal("1.00"), ge=0)
    alert_webhook_url: SecretStr | None = None
    trader_api_token: str = Field(default="dev-trader-token", min_length=16)
    hyperliquid_api_url: str = "https://api.hyperliquid.xyz"
    hyperliquid_timeout_seconds: float = Field(default=10.0, gt=0, le=60)
    cmc_public_api_url: str = "https://pro-api.coinmarketcap.com/public-api"
    cmc_timeout_seconds: float = Field(default=10.0, gt=0, le=60)
    sentiment_enabled: bool = True
    market_live_enabled: bool = True
    market_live_stale_seconds: float = Field(default=15.0, gt=1, le=300)
    market_live_queue_size: int = Field(default=2_000, ge=100, le=100_000)
    hyperliquid_testnet_private_key: SecretStr | None = None
    hyperliquid_testnet_account_address: str | None = Field(
        default=None, pattern=r"^0x[0-9a-fA-F]{40}$"
    )
    # MAINNET is read-only: a public account address is enough and no signing key is ever loaded.
    hyperliquid_mainnet_account_address: str | None = Field(
        default=None, pattern=r"^0x[0-9a-fA-F]{40}$"
    )

    @property
    def active_model_profile(self) -> str:
        """Return the provider/model identity displayed and persisted by the desk."""
        return (
            f"openrouter:{self.openrouter_model}" if self.openrouter_api_key else self.model_profile
        )

    @field_validator(
        "hyperliquid_testnet_private_key",
        "hyperliquid_testnet_account_address",
        "hyperliquid_mainnet_account_address",
        "openrouter_reasoning_effort",
        "alert_webhook_url",
        mode="before",
    )
    @classmethod
    def empty_testnet_secret_is_unset(cls, value: object) -> object:
        return None if value == "" else value

    @model_validator(mode="after")
    def reject_development_token_in_production(self) -> "Settings":
        if self.app_env.lower() == "production" and self.trader_api_token == "dev-trader-token":
            raise ValueError("production requires an explicit TRADER_API_TOKEN")
        network = self.execution_network.upper()
        if network == "MAINNET":
            if self.hyperliquid_mainnet_account_address is None:
                raise ValueError(
                    "MAINNET read-only mode requires HYPERLIQUID_MAINNET_ACCOUNT_ADDRESS"
                )
            if self.approval_mode != "approval":
                raise ValueError("MAINNET always requires per-order approval; unset APPROVAL_MODE")
            if self.hyperliquid_testnet_private_key is not None:
                raise ValueError(
                    "testnet and mainnet credentials are never loaded together; "
                    "unset HYPERLIQUID_TESTNET_PRIVATE_KEY for the MAINNET profile"
                )
        if network not in {"PAPER", "TESTNET", "MAINNET"}:
            raise ValueError("EXECUTION_NETWORK must be PAPER, TESTNET or MAINNET")
        if network == "TESTNET" and (
            self.hyperliquid_testnet_private_key is None
            or self.hyperliquid_testnet_account_address is None
        ):
            raise ValueError(
                "TESTNET execution requires HYPERLIQUID_TESTNET_PRIVATE_KEY and "
                "HYPERLIQUID_TESTNET_ACCOUNT_ADDRESS"
            )
        self.execution_network = network
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
