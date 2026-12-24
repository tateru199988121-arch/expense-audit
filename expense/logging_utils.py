"""Structured JSON logging to stderr for CLI and HTTP server observability."""

from datetime import datetime, timezone
import logging
import sys
from typing import Any, Dict, Optional, TextIO

from expense.jsonout import dumps

_RESERVED_RECORD_ATTRS = frozenset(
    {
        "args",
        "asctime",
        "created",
        "exc_info",
        "exc_text",
        "filename",
        "funcName",
        "levelname",
        "levelno",
        "lineno",
        "module",
        "msecs",
        "message",
        "msg",
        "name",
        "pathname",
        "process",
        "processName",
        "relativeCreated",
        "stack_info",
        "taskName",
        "thread",
        "threadName",
    }
)


class JsonLogFormatter(logging.Formatter):
    """Render each log record as a single compact UTF-8 JSON line."""

    def format(self, record: logging.LogRecord) -> str:
        payload: Dict[str, Any] = {
            "timestamp": datetime.fromtimestamp(record.created, tz=timezone.utc).isoformat(
                timespec="milliseconds"
            ),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage().replace("\r", " ").replace("\n", " "),
        }
        for key, value in record.__dict__.items():
            if key in _RESERVED_RECORD_ATTRS or key.startswith("_"):
                continue
            if value is None or isinstance(value, (str, int, float, bool, list, dict)):
                payload[key] = value
            else:
                payload[key] = str(value)
        return dumps(payload)


def configure_logging(
    level: int = logging.INFO,
    stream: Optional[TextIO] = None,
    *,
    force: bool = False,
) -> logging.Logger:
    """Configure the root 'expense' logger to write JSON lines to stderr."""
    logger = logging.getLogger("expense")
    if force:
        for handler in list(logger.handlers):
            logger.removeHandler(handler)
    if not logger.handlers:
        handler = logging.StreamHandler(stream if stream is not None else sys.stderr)
        handler.setFormatter(JsonLogFormatter())
        logger.addHandler(handler)
    logger.setLevel(level)
    logger.propagate = False
    return logger


def get_logger(name: str) -> logging.Logger:
    """Return a child logger under 'expense', ensuring JSON stderr handler exists."""
    configure_logging()
    return logging.getLogger(name)
