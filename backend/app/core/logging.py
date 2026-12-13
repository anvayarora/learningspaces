"""Structured JSON logging with request correlation identifiers."""

from __future__ import annotations

import json
import logging
import re
import sys
from contextvars import ContextVar
from datetime import UTC, datetime

request_id_ctx: ContextVar[str] = ContextVar("request_id", default="-")

_RESERVED = set(logging.LogRecord("", 0, "", 0, "", (), None).__dict__)
_QUERY_CREDENTIAL = re.compile(
    r"([?&](?:access_token|refresh_token|auth_token|id_token|token)=)[^&\s\"'<>]+",
    re.IGNORECASE,
)
_SECRET_KEY = re.compile(r"(?:access|refresh|auth|id)?_?token|password|api_?key|secret", re.I)


def _redact(value):
    if isinstance(value, str):
        return _QUERY_CREDENTIAL.sub(r"\1[REDACTED]", value)
    if isinstance(value, dict):
        return {
            key: "[REDACTED]" if _SECRET_KEY.search(str(key)) else _redact(item)
            for key, item in value.items()
        }
    if isinstance(value, (list, tuple)):
        return [_redact(item) for item in value]
    return value


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: dict = {
            "ts": datetime.now(UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "message": _redact(record.getMessage()),
            "request_id": request_id_ctx.get(),
        }
        if record.exc_info:
            payload["exception"] = _redact(self.formatException(record.exc_info))
        for key, value in record.__dict__.items():
            if key not in _RESERVED and key not in payload and not key.startswith("_"):
                try:
                    json.dumps(value)
                except TypeError:
                    value = str(value)
                payload[key] = "[REDACTED]" if _SECRET_KEY.search(key) else _redact(value)
        return json.dumps(payload, ensure_ascii=True)


def configure_logging(level: str = "INFO") -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(level.upper())

    # One access line per request comes from app.access; silence uvicorn's duplicate.
    for name in ("uvicorn", "uvicorn.error"):
        logger = logging.getLogger(name)
        logger.handlers = []
        logger.propagate = True
    access = logging.getLogger("uvicorn.access")
    access.handlers = []
    access.propagate = False
    access.setLevel(logging.WARNING)
