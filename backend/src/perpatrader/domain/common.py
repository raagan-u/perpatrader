from datetime import UTC, datetime
from decimal import Decimal

from pydantic import AwareDatetime, BaseModel, ConfigDict, field_validator


class DomainModel(BaseModel):
    """Strict immutable value object used at application boundaries."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    @field_validator("*", mode="before")
    @classmethod
    def reject_floats_for_decimals(cls, value: object) -> object:
        if isinstance(value, float):
            raise ValueError("floating-point values are not accepted; use Decimal or a string")
        return value


def ensure_utc(value: AwareDatetime) -> datetime:
    """Pydantic guarantees awareness; normalize it for stable comparisons."""

    return value.astimezone(UTC)


def decimal_text(value: Decimal) -> str:
    return format(value, "f")
