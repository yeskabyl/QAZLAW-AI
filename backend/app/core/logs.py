"""Structured logs that cannot contain document text.

A log line holds a fixed event name and fields from a short list. Message arguments, unknown fields and
the text of exceptions are dropped, because any of them can carry a piece of a contract: a validation
error, for example, quotes the value it rejects. Of a longer message only the first line is kept: asyncio
reports a forgotten error with its whole text from the second line on.
"""

import json
import logging
import sys
import traceback
from datetime import UTC, datetime
from types import TracebackType

# Identifiers, sizes and outcomes. Anything else is replaced by a note that it was left out.
FIELDS = frozenset(
    {
        "task_id",
        "step_id",
        "span_id",
        "document_id",
        "act_id",
        "language",
        "edition_date",
        "agent",
        "tool",
        "skill",
        "model",
        "kind",
        "status",
        "outcome",
        "failure",
        "stop_reason",
        "attempt",
        "seq",
        "count",
        "size",
        "duration_ms",
        "input_tokens",
        "output_tokens",
        "method",
        "route",
        "http_status",
        "service",
    }
)
_STANDARD = frozenset(logging.makeLogRecord({}).__dict__) | {"message", "asctime", "taskName"}
_MAX_FIELD = 120


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        entry: dict[str, object] = {
            "at": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname.lower(),
            "logger": record.name,
            "event": str(record.msg).partition("\n")[0][:200],  # the template, without its arguments
        }
        left_out = 0
        for name, value in record.__dict__.items():
            if name in _STANDARD:
                continue
            if name in FIELDS and isinstance(value, str | int | float | bool | None):
                entry[name] = value[:_MAX_FIELD] if isinstance(value, str) else value
            else:
                left_out += 1
        if record.args or left_out:
            entry["fields_left_out"] = left_out + bool(record.args)
        if record.exc_info and record.exc_info[0] is not None:
            entry["error"] = record.exc_info[0].__name__
            entry["at_code"] = [
                f"{frame.filename.replace(chr(92), '/').rsplit('/', 1)[-1]}:{frame.lineno}"
                for frame in traceback.extract_tb(record.exc_info[2])[-6:]
            ]
        return json.dumps(entry, ensure_ascii=False)


def configure_logging(level: int = logging.INFO) -> None:
    """Send every logger through the formatter above, including those of libraries."""
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(level)
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access", "sqlalchemy", "httpx", "httpx2"):
        logger = logging.getLogger(name)
        logger.handlers = []
        logger.propagate = True
    for name in ("uvicorn.access", "httpx", "httpx2"):  # they print full URLs
        logging.getLogger(name).disabled = True
    sys.excepthook = _crashed


def _crashed(kind: type[BaseException], error: BaseException, trace: TracebackType | None) -> None:
    """The last words of a process. Python would print the text of the error, which can quote a document."""
    if issubclass(kind, KeyboardInterrupt):
        sys.__excepthook__(kind, error, trace)
    else:
        logging.getLogger(__name__).critical("crashed", exc_info=(kind, error, trace))
