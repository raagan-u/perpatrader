from decimal import Decimal
from enum import StrEnum

from pydantic import AwareDatetime, Field

from perpatrader.domain.common import DomainModel, decimal_text, ensure_utc
from perpatrader.domain.orders import OrderIntent


class Network(StrEnum):
    PAPER = "PAPER"
    TESTNET = "TESTNET"
    MAINNET = "MAINNET"


class GateCode(StrEnum):
    NETWORK = "NETWORK"
    SYMBOL = "SYMBOL"
    OPERATING_STATE = "OPERATING_STATE"
    ORDER_NOTIONAL = "ORDER_NOTIONAL"
    POSITION_NOTIONAL = "POSITION_NOTIONAL"
    TOTAL_EXPOSURE = "TOTAL_EXPOSURE"
    LEVERAGE = "LEVERAGE"
    DAILY_LOSS = "DAILY_LOSS"
    MARKET_FRESHNESS = "MARKET_FRESHNESS"
    ACCOUNT_FRESHNESS = "ACCOUNT_FRESHNESS"
    PRICE_BAND = "PRICE_BAND"
    MANDATORY_STOP = "MANDATORY_STOP"
    APPROVAL = "APPROVAL"


class RiskLimits(DomainModel):
    version: str = "risk-limits-v1"
    network: Network
    allowed_symbols: frozenset[str]
    max_order_notional: Decimal = Field(gt=0)
    max_position_notional: Decimal = Field(gt=0)
    max_total_exposure: Decimal = Field(gt=0)
    max_leverage: int = Field(ge=1)
    max_daily_loss: Decimal = Field(gt=0)
    max_price_deviation_bps: Decimal = Field(ge=0)
    market_max_age_seconds: int = Field(gt=0)
    account_max_age_seconds: int = Field(gt=0)


class RiskContext(DomainModel):
    as_of: AwareDatetime
    network: Network
    mark_price: Decimal = Field(gt=0)
    market_available_at: AwareDatetime
    account_available_at: AwareDatetime
    daily_pnl: Decimal
    current_position_notional: Decimal = Field(ge=0)
    total_exposure: Decimal = Field(ge=0)
    kill_switch_active: bool = False
    system_halted: bool = False
    user_suspended: bool = False
    approval_valid: bool = False


class GateCheck(DomainModel):
    code: GateCode
    passed: bool
    observed: str
    limit: str | None = None
    message: str


class GateDecision(DomainModel):
    limits_version: str
    passed: bool
    checks: tuple[GateCheck, ...]


class RiskGate:
    """Pure fail-closed gate; it performs no I/O and calls no model."""

    def evaluate(
        self, *, intent: OrderIntent, context: RiskContext, limits: RiskLimits
    ) -> GateDecision:
        """Execution calls this immediately before venue work and persists all checks."""
        market_age = (
            ensure_utc(context.as_of) - ensure_utc(context.market_available_at)
        ).total_seconds()
        account_age = (
            ensure_utc(context.as_of) - ensure_utc(context.account_available_at)
        ).total_seconds()
        deviation_bps = (
            abs(intent.limit_price - context.mark_price) / context.mark_price * Decimal(10_000)
        )
        operating = (
            not (context.kill_switch_active or context.system_halted or context.user_suspended)
            or intent.reduce_only
        )
        projected_position = context.current_position_notional + intent.notional
        projected_exposure = context.total_exposure + intent.notional

        checks = (
            self._check(
                GateCode.NETWORK, context.network is limits.network, context.network, limits.network
            ),
            self._check(
                GateCode.SYMBOL,
                intent.symbol in limits.allowed_symbols or intent.reduce_only,
                intent.symbol,
                ",".join(sorted(limits.allowed_symbols)),
            ),
            self._check(GateCode.OPERATING_STATE, operating, str(operating)),
            self._check(
                GateCode.ORDER_NOTIONAL,
                intent.notional <= limits.max_order_notional or intent.reduce_only,
                decimal_text(intent.notional),
                decimal_text(limits.max_order_notional),
            ),
            self._check(
                GateCode.POSITION_NOTIONAL,
                projected_position <= limits.max_position_notional or intent.reduce_only,
                decimal_text(projected_position),
                decimal_text(limits.max_position_notional),
            ),
            self._check(
                GateCode.TOTAL_EXPOSURE,
                projected_exposure <= limits.max_total_exposure or intent.reduce_only,
                decimal_text(projected_exposure),
                decimal_text(limits.max_total_exposure),
            ),
            self._check(
                GateCode.LEVERAGE,
                intent.leverage <= limits.max_leverage,
                str(intent.leverage),
                str(limits.max_leverage),
            ),
            self._check(
                GateCode.DAILY_LOSS,
                context.daily_pnl > -limits.max_daily_loss or intent.reduce_only,
                decimal_text(context.daily_pnl),
                decimal_text(-limits.max_daily_loss),
            ),
            self._check(
                GateCode.MARKET_FRESHNESS,
                0 <= market_age <= limits.market_max_age_seconds,
                f"{market_age:.3f}s",
                f"{limits.market_max_age_seconds}s",
            ),
            self._check(
                GateCode.ACCOUNT_FRESHNESS,
                0 <= account_age <= limits.account_max_age_seconds,
                f"{account_age:.3f}s",
                f"{limits.account_max_age_seconds}s",
            ),
            self._check(
                GateCode.PRICE_BAND,
                deviation_bps <= limits.max_price_deviation_bps,
                decimal_text(deviation_bps),
                decimal_text(limits.max_price_deviation_bps),
            ),
            self._check(
                GateCode.MANDATORY_STOP,
                intent.reduce_only or intent.stop_loss is not None,
                "present" if intent.stop_loss is not None else "missing",
                "required for opening orders",
            ),
            self._check(GateCode.APPROVAL, context.approval_valid, str(context.approval_valid)),
        )
        return GateDecision(
            limits_version=limits.version,
            passed=all(check.passed for check in checks),
            checks=checks,
        )

    @staticmethod
    def _check(
        code: GateCode,
        passed: bool,
        observed: object,
        limit: object | None = None,
    ) -> GateCheck:
        return GateCheck(
            code=code,
            passed=passed,
            observed=str(observed),
            limit=None if limit is None else str(limit),
            message="passed" if passed else f"{code.value.lower()} check failed",
        )
