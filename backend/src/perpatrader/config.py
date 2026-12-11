from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_env: str = "development"
    database_url: str = "postgresql+asyncpg://perpatrader:perpatrader@localhost:5432/perpatrader"
    execution_network: str = "paper"
    model_profile: str = "free"
    trader_api_token: str = Field(default="dev-trader-token", min_length=16)


@lru_cache
def get_settings() -> Settings:
    return Settings()
