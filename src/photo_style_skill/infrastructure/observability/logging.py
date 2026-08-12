from __future__ import annotations

import json
import logging
from datetime import UTC, datetime
from typing import Any


class JsonFormatter(logging.Formatter):
    _safe_fields = (
        "request_id",
        "job_id",
        "tenant_id",
        "provider",
        "stage",
        "duration_ms",
        "worker_id",
        "gpu_id",
        "retry_count",
        "error_code",
        "model_revision",
        "method",
        "route",
        "status_code",
    )

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.now(UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        for field in self._safe_fields:
            value = getattr(record, field, None)
            if value is not None:
                payload[field] = value
        return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))


def configure_logging(level: str) -> None:
    handler = logging.StreamHandler()
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.handlers.clear()
    root.addHandler(handler)
    root.setLevel(level.upper())
    for logger_name in ("botocore", "httpcore", "httpx", "uvicorn.access"):
        logging.getLogger(logger_name).setLevel(logging.WARNING)
