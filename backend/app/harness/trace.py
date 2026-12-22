"""Timed records of everything that happens in a task: runs, model calls, tool calls and waits."""

import asyncio
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import uuid4

from app.harness.contracts import SpanKind, TraceSpan
from app.harness.limits import LimitReached
from app.ports import Journal
from app.schemas.base import AgentId
from app.schemas.run import NO_USAGE, Failure, Usage

type Clock = Callable[[], datetime]


def utc_now() -> datetime:
    return datetime.now(UTC)


class Interrupted(Exception):
    """Work that stops on purpose, for example to wait for a person. It is not a failure."""


@dataclass
class OpenSpan:
    """What is known about a piece of work so far. Identifiers and numbers only, never content."""

    span_id: str
    failure: Failure | None = None
    usage: Usage = NO_USAGE
    input_ref: str | None = None
    output_ref: str | None = None


class Tracer:
    def __init__(self, journal: Journal, task_id: str, clock: Clock = utc_now) -> None:
        self._journal = journal
        self._task_id = task_id
        self._clock = clock

    async def keep(self, content: str) -> str:
        """Store content under access control and return the reference that a span may hold."""
        return await self._journal.keep(self._task_id, content)

    @asynccontextmanager
    async def span(
        self,
        kind: SpanKind,
        name: str,
        *,
        agent: AgentId | None = None,
        parent: OpenSpan | None = None,
        attempt: int = 1,
    ) -> AsyncIterator[OpenSpan]:
        span, started = OpenSpan(span_id=str(uuid4())), self._clock()
        try:
            yield span
        except asyncio.CancelledError:
            span.failure = span.failure or Failure.CANCELLED
            raise
        except LimitReached:
            span.failure = span.failure or Failure.BUDGET_EXHAUSTED
            raise
        except Interrupted:
            raise
        except Exception:
            span.failure = span.failure or Failure.UNAVAILABLE
            raise
        finally:
            await self._journal.record_span(
                TraceSpan(
                    span_id=span.span_id,
                    parent_id=parent.span_id if parent else None,
                    task_id=self._task_id,
                    agent=agent,
                    kind=kind,
                    name=name,
                    started_at=started,
                    ended_at=self._clock(),
                    attempt=attempt,
                    failure=span.failure,
                    usage=span.usage,
                    input_ref=span.input_ref,
                    output_ref=span.output_ref,
                )
            )
