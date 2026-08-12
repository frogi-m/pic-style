from __future__ import annotations

import json
import logging

from photo_style_skill.infrastructure.observability.logging import (
    JsonFormatter,
    configure_logging,
)


def test_json_formatter_only_copies_allowlisted_context() -> None:
    record = logging.LogRecord(
        name="photo_style_skill.test",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="request completed",
        args=(),
        exc_info=None,
    )
    record.__dict__.update(
        request_id="request-1",
        route="/jobs/{job_id}",
        api_key="must-not-be-logged",
    )

    payload = json.loads(JsonFormatter().format(record))

    assert payload["request_id"] == "request-1"
    assert payload["route"] == "/jobs/{job_id}"
    assert "api_key" not in payload


def test_request_libraries_do_not_emit_full_urls_at_info_level() -> None:
    configure_logging("INFO")

    for logger_name in ("botocore", "httpcore", "httpx", "uvicorn.access"):
        assert logging.getLogger(logger_name).getEffectiveLevel() >= logging.WARNING
