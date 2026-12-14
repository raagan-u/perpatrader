import json

import httpx
import pytest

from perpatrader.application.alerts import AlertKind
from perpatrader.infrastructure.alerts import DiscordWebhookAlerter


@pytest.mark.asyncio
async def test_discord_alert_posts_network_tagged_content_without_mentions(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["body"] = json.loads(request.content)
        return httpx.Response(204)

    real_client = httpx.AsyncClient
    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda **kwargs: real_client(transport=httpx.MockTransport(handler), **kwargs),
    )
    await DiscordWebhookAlerter("https://discord.test/hook").send(
        AlertKind.KILL_SWITCH, network="TESTNET", message="armed @everyone"
    )
    body = captured["body"]
    assert isinstance(body, dict)
    assert body["content"].startswith("**[TESTNET] KILL_SWITCH**")
    assert body["allowed_mentions"] == {"parse": []}
