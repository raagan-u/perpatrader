import json
import logging

from perpatrader.observability import (
    JsonLogFormatter,
    bind_request_id,
    reset_request_id,
)


def test_json_log_formatter_carries_request_run_and_order_ids() -> None:
    token = bind_request_id("request-123")
    try:
        record = logging.LogRecord(
            name="perpatrader.test",
            level=logging.INFO,
            pathname=__file__,
            lineno=10,
            msg="order_transition",
            args=(),
            exc_info=None,
        )
        record.event = "order_transition"
        record.run_id = "run-123"
        record.order_id = "order-123"

        payload = json.loads(JsonLogFormatter().format(record))
    finally:
        reset_request_id(token)

    assert payload["event"] == "order_transition"
    assert payload["request_id"] == "request-123"
    assert payload["run_id"] == "run-123"
    assert payload["order_id"] == "order-123"
