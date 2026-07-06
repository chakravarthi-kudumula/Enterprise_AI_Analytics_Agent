from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from typing import Any


class JsonLogFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        for attribute in ["request_id", "path", "method", "status_code", "latency_ms", "event_name", "run_id"]:
            value = getattr(record, attribute, None)
            if value not in (None, ""):
                payload[attribute] = value
        details = getattr(record, "details", None)
        if isinstance(details, dict):
            payload.update(details)
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=True)


def configure_logging(*, level: str, use_json: bool) -> None:
    root_logger = logging.getLogger()
    if root_logger.handlers:
        return
    handler = logging.StreamHandler()
    handler.setFormatter(JsonLogFormatter() if use_json else logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
    root_logger.addHandler(handler)
    root_logger.setLevel(level.upper())


def get_logger(name: str) -> logging.Logger:
    return logging.getLogger(name)


def log_application_event(logger: logging.Logger, event_name: str, **details: Any) -> None:
    logger.info(
        event_name,
        extra={
            "event_name": event_name,
            "details": details,
            "run_id": details.get("run_id", ""),
        },
    )
