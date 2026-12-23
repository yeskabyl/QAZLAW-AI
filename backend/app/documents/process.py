"""Starts the reader in a process of its own: with limits, without our settings and secrets.

If a hostile file breaks the reader, only this process is lost. It could still see what the user of the worker
can see, so a public installation should run it in a stronger sandbox (docs/architecture.md, section 10).
"""

import os
import subprocess
import sys
from pathlib import Path

from pydantic import ValidationError

from app.documents.files import FileKind
from app.ports import ContractRejected
from app.schemas.base import Schema
from app.schemas.contract import ParseWarning, Rejection

TIME_LIMIT_S = 60.0
_MEMORY = 1536 * 1024 * 1024
_ROOT = Path(__file__).parents[2]

_CHILD = f"""
import sys
sys.path.insert(0, sys.argv[1])
try:
    import resource as limits
except ImportError:
    limits = None  # Windows has none, but there only developers run this
if limits:
    most_seconds = {int(TIME_LIMIT_S)}
    for name, most in (("AS", {_MEMORY}), ("CPU", most_seconds), ("FSIZE", 0), ("NPROC", 0), ("CORE", 0)):
        limits.setrlimit(getattr(limits, "RLIMIT_" + name), (most, most))
from app.documents.reader import main
main()
"""


class ReadLine(Schema):
    text: str
    page: int | None = None
    wraps: bool = False
    column: int = 0


class ReadText(Schema):
    lines: tuple[ReadLine, ...]
    warnings: tuple[ParseWarning, ...]


class _Refusal(Schema):
    reason: Rejection


def read_file(kind: FileKind, data: bytes, time_limit_s: float = TIME_LIMIT_S) -> ReadText:
    """Raises ``ContractRejected``. What comes back is checked like any other untrusted input."""
    needed = {name: os.environ[name] for name in ("SYSTEMROOT",) if name in os.environ}  # Windows
    try:
        done = subprocess.run(
            [sys.executable, "-I", "-B", "-c", _CHILD, str(_ROOT), kind],
            input=data,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=time_limit_s,
            env=needed,
            check=False,
        )
    except subprocess.TimeoutExpired as error:
        raise ContractRejected(Rejection.TOO_LONG) from error
    try:
        return ReadText.model_validate_json(done.stdout)
    except ValidationError:
        pass
    try:
        reason = _Refusal.model_validate_json(done.stdout).reason
    except ValidationError:
        reason = Rejection.BROKEN
    raise ContractRejected(reason)
