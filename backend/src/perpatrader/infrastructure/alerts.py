import httpx

from perpatrader.application.alerts import AlertKind


class DiscordWebhookAlerter:
    """Post one-line operational alerts to a Discord webhook; every alert names its network."""

    def __init__(self, webhook_url: str, *, timeout_seconds: float = 5.0) -> None:
        self._webhook_url = webhook_url
        self._timeout = timeout_seconds

    async def send(self, kind: AlertKind, *, network: str, message: str) -> None:
        content = f"**[{network}] {kind.value}** {message}"[:1_900]
        async with httpx.AsyncClient(timeout=self._timeout) as client:
            response = await client.post(
                self._webhook_url,
                json={"content": content, "allowed_mentions": {"parse": []}},
            )
            response.raise_for_status()
