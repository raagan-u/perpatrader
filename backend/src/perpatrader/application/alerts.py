import logging
from enum import StrEnum
from typing import Protocol

from perpatrader.observability import log_event

logger = logging.getLogger(__name__)


class AlertKind(StrEnum):
    FILL = "FILL"
    GATE_REJECTION = "GATE_REJECTION"
    KILL_SWITCH = "KILL_SWITCH"
    PIPELINE_FAILURE = "PIPELINE_FAILURE"


class Alerter(Protocol):
    async def send(self, kind: AlertKind, *, network: str, message: str) -> None: ...


class NullAlerter:
    """Default alert channel: structured logs only, so the keyless desk needs no webhook."""

    async def send(self, kind: AlertKind, *, network: str, message: str) -> None:
        log_event(logger, "alert_suppressed", alert_kind=kind.value, network=network)


async def notify(alerter: Alerter | None, kind: AlertKind, *, network: str, message: str) -> None:
    """Deliver an alert without ever letting a channel outage affect trading or the API."""
    if alerter is None:
        return
    try:
        await alerter.send(kind, network=network, message=message)
    except Exception:
        logger.exception("alert_delivery_failed", extra={"event": "alert_delivery_failed"})
