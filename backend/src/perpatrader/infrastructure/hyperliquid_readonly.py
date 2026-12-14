from typing import Any, cast

from hyperliquid.info import Info  # type: ignore[import-untyped]
from hyperliquid.utils import constants  # type: ignore[import-untyped]

from perpatrader.infrastructure.hyperliquid_execution import HyperliquidInfoClient

MAINNET_API_URL = constants.MAINNET_API_URL


class HyperliquidMainnetReadOnlyGateway:
    """Official-SDK info client pinned to mainnet; it has no exchange client and no signer."""

    def __init__(
        self,
        *,
        account_address: str,
        timeout_seconds: float,
        info: HyperliquidInfoClient | None = None,
    ) -> None:
        self.account_address = account_address
        self.info = info or cast(
            HyperliquidInfoClient,
            Info(MAINNET_API_URL, skip_ws=True, timeout=timeout_seconds),
        )

    def account_state(self) -> dict[str, Any]:
        return self.info.user_state(self.account_address)

    def open_orders(self) -> list[dict[str, Any]]:
        return self.info.frontend_open_orders(self.account_address)
