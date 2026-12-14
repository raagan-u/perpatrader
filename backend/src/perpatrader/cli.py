"""Operator command line: arm or re-arm the kill switch without the API, UI or any LLM.

uv run python -m perpatrader.cli kill [--flatten]
uv run python -m perpatrader.cli rearm
uv run python -m perpatrader.cli status
"""

import argparse
import asyncio
import sys

from sqlalchemy.ext.asyncio import AsyncSession

from perpatrader.api.auth import DESK_ACTOR_ID
from perpatrader.application.alerts import NullAlerter
from perpatrader.application.execution import ApprovalExecutionService, MainnetLockedError
from perpatrader.config import Settings, get_settings
from perpatrader.domain.risk import Network
from perpatrader.infrastructure.alerts import DiscordWebhookAlerter
from perpatrader.infrastructure.db import Database
from perpatrader.infrastructure.db.execution_repository import SqlAlchemyExecutionStore
from perpatrader.infrastructure.db.mainnet_execution_repository import (
    MainnetReadOnlyExecutionStore,
)
from perpatrader.infrastructure.db.testnet_execution_repository import (
    SqlAlchemyTestnetExecutionStore,
)
from perpatrader.infrastructure.hyperliquid_execution import HyperliquidTestnetGateway
from perpatrader.infrastructure.hyperliquid_readonly import HyperliquidMainnetReadOnlyGateway

CLI_ACTOR = DESK_ACTOR_ID  # same principal as the UI, so the kill switch is one switch


def build_service(settings: Settings, session: AsyncSession) -> ApprovalExecutionService:
    """Compose the same execution service the API uses for the configured network."""
    alerter = (
        DiscordWebhookAlerter(settings.alert_webhook_url.get_secret_value())
        if settings.alert_webhook_url is not None
        else NullAlerter()
    )
    if Network(settings.execution_network) is Network.MAINNET:
        address = settings.hyperliquid_mainnet_account_address
        if address is None:  # pragma: no cover - validated by Settings
            raise ValueError("missing MAINNET account address")
        mainnet_gateway = HyperliquidMainnetReadOnlyGateway(
            account_address=address, timeout_seconds=settings.hyperliquid_timeout_seconds
        )
        return ApprovalExecutionService(
            MainnetReadOnlyExecutionStore(gateway=mainnet_gateway),
            network=Network.MAINNET,
            alerter=alerter,
        )
    if Network(settings.execution_network) is Network.TESTNET:
        key = settings.hyperliquid_testnet_private_key
        address = settings.hyperliquid_testnet_account_address
        if key is None or address is None:  # pragma: no cover - validated by Settings
            raise ValueError("missing TESTNET wallet configuration")
        gateway = HyperliquidTestnetGateway(
            private_key=key.get_secret_value(),
            account_address=address,
            timeout_seconds=settings.hyperliquid_timeout_seconds,
        )
        testnet_store = SqlAlchemyTestnetExecutionStore(
            session, model_profile=settings.active_model_profile, gateway=gateway
        )
        return ApprovalExecutionService(testnet_store, network=Network.TESTNET, alerter=alerter)
    paper_store = SqlAlchemyExecutionStore(session, model_profile=settings.active_model_profile)
    return ApprovalExecutionService(paper_store, network=Network.PAPER, alerter=alerter)


async def run(command: str, *, flatten: bool) -> int:
    settings = get_settings()
    database = Database(settings.database_url)
    try:
        async with database.session_factory() as session:
            service = build_service(settings, session)
            if command == "status":
                desk = await service.store.desk(
                    CLI_ACTOR, model_profile=settings.active_model_profile
                )
            else:
                desk = await service.set_kill_switch(
                    CLI_ACTOR, active=command == "kill", flatten=flatten, source="cli"
                )
            state = "ARMED (trading blocked)" if desk.account.kill_switch_active else "re-armed"
            print(f"[{desk.network.value}] kill switch: {state}")
            return 0
    finally:
        await database.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(prog="perpatrader.cli")
    parser.add_argument("command", choices=["kill", "rearm", "status"])
    parser.add_argument("--flatten", action="store_true", help="also flatten positions (kill only)")
    args = parser.parse_args()
    if args.flatten and args.command != "kill":
        parser.error("--flatten is only valid with 'kill'")
    try:
        code = asyncio.run(run(args.command, flatten=args.flatten))
    except MainnetLockedError as exc:
        print(f"refused: {exc}", file=sys.stderr)
        code = 1
    sys.exit(code)


if __name__ == "__main__":
    main()
