"""Structured JSON logging with request-ID correlation. Never log secrets."""

from __future__ import annotations

import contextvars
import json
import logging
import sys
from datetime import UTC, datetime

request_id_var: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "request_id", default=None
)

_REDACT_KEYS = {"api_key", "x-api-key", "authorization", "secret", "password", "pepper", "token"}


def redact(obj):  # noqa: ANN001 - generic helper
    if isinstance(obj, dict):
        return {
            k: ("[redacted]" if k.lower() in _REDACT_KEYS else redact(v)) for k, v in obj.items()
        }
    if isinstance(obj, list):
        return [redact(v) for v in obj]
    return obj


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "ts": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
        }
        rid = request_id_var.get()
        if rid:
            payload["request_id"] = rid
        extra = getattr(record, "extra_fields", None)
        if extra:
            payload.update(redact(extra))
        if record.exc_info:
            payload["exc_type"] = record.exc_info[0].__name__ if record.exc_info[0] else None
        return json.dumps(payload, default=str)


class PlainFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        rid = request_id_var.get()
        base = f"{record.levelname} {record.name}: {record.getMessage()}"
        extra = getattr(record, "extra_fields", None)
        if extra:
            base += " " + json.dumps(redact(extra), default=str)
        if rid:
            base += f" request_id={rid}"
        return base


# P-01b (PM addition C): a price a reader types never reaches a log. The page keeps it in the
# URL fragment, which browsers never send; a `price` query parameter sent anyway is cut from the
# request line of any access log record before it is written.
PRIVATE_QUERY = frozenset({"price"})


class DropPrivateQuery(logging.Filter):
    """Remove PRIVATE_QUERY parameters from uvicorn access records (args: client, method, path,
    http version, status), whatever their case or percent-encoding."""

    def filter(self, record: logging.LogRecord) -> bool:
        from urllib.parse import unquote_plus

        args = record.args
        if isinstance(args, tuple) and len(args) >= 3 and isinstance(args[2], str):
            path, sep, query = args[2].partition("?")
            if sep:
                kept = [
                    p
                    for p in query.split("&")
                    if unquote_plus(p.split("=", 1)[0]).strip().lower() not in PRIVATE_QUERY
                ]
                record.args = (*args[:2], path + ("?" + "&".join(kept) if kept else ""),
                               *args[3:])  # fmt: skip
        return True


def configure_logging(level: str = "INFO", json_output: bool = True) -> None:
    root = logging.getLogger()
    root.handlers.clear()
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter() if json_output else PlainFormatter())
    root.addHandler(handler)
    root.setLevel(level.upper())
    access = logging.getLogger("uvicorn.access")
    access.setLevel(logging.WARNING)  # request lines are logged by app.http, without queries
    if not any(isinstance(f, DropPrivateQuery) for f in access.filters):
        access.addFilter(DropPrivateQuery())


def log_event(logger: logging.Logger, level: int, msg: str, **fields) -> None:
    logger.log(level, msg, extra={"extra_fields": fields})
