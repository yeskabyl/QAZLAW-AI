"""Tasks in PostgreSQL: the event log and the queue, in one table each and one transaction.

A worker takes a task by writing a lease into its row. ``SKIP LOCKED`` lets several workers look for work at
once without waiting for each other or taking the same task.
"""

from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

from pydantic import AwareDatetime, NonNegativeInt
from sqlalchemy import BigInteger, ColumnElement, delete, func, insert, or_, select, update
from sqlalchemy.exc import DBAPIError, InterfaceError, OperationalError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.signals import WORK, Signals, task_channel
from app.database.engine import Sessions
from app.database.models import Task, TaskEvent, TraceSpanRow
from app.ports import ClaimedTask, ConcurrentWrite, Lease, StoreUnavailable
from app.schemas.base import NonEmpty, Schema
from app.schemas.run import Usage
from app.schemas.state import (
    ENDED,
    RecordedEvent,
    StatusChanged,
    TaskRequest,
    TaskState,
    TaskStatus,
    replay,
)


@asynccontextmanager
async def transaction(sessions: Sessions) -> AsyncIterator[AsyncSession]:
    """One transaction. A lost connection becomes ``StoreUnavailable``, which callers may retry."""
    try:
        async with sessions.begin() as session:
            yield session
    except (OSError, InterfaceError, OperationalError) as error:
        raise StoreUnavailable from error
    except DBAPIError as error:
        if error.connection_invalidated:
            raise StoreUnavailable from error
        raise


class OwnedTask(Schema):
    """What the list of tasks shows. The rest is in the events."""

    task_id: NonEmpty
    request: TaskRequest
    status: TaskStatus
    version: NonNegativeInt
    created_at: AwareDatetime


def _owned(row: Task) -> OwnedTask:
    return OwnedTask(
        task_id=str(row.id),
        request=TaskRequest.model_validate(row.request),
        status=TaskStatus(row.status),
        version=row.version,
        created_at=row.created_at,
    )


_ENDED = tuple(status.value for status in ENDED)


class PostgresTasks:
    """Implements ``TaskStore`` and ``TaskQueue``."""

    def __init__(self, sessions: Sessions, signals: Signals) -> None:
        self._sessions = sessions
        self._signals = signals

    # --- Event log ---

    async def create(self, task_id: str, owner_id: str, request: TaskRequest) -> None:
        async with transaction(self._sessions) as session:
            session.add(
                Task(id=UUID(task_id), owner_id=UUID(owner_id), request=request.model_dump(mode="json"))
            )
        await self._signals.send(WORK)

    async def load(self, task_id: str) -> TaskState:
        async with transaction(self._sessions) as session:
            request = await session.scalar(select(Task.request).where(Task.id == UUID(task_id)))
            if request is None:
                raise LookupError(task_id)
            events = await self._events(session, task_id)
        initial = TaskState(task_id=task_id, request=TaskRequest.model_validate(request))
        return replay(initial, events)

    async def events(self, task_id: str, after: int = 0) -> Sequence[RecordedEvent]:
        async with transaction(self._sessions) as session:
            return await self._events(session, task_id, after)

    async def _events(self, session: AsyncSession, task_id: str, after: int = 0) -> list[RecordedEvent]:
        rows = await session.scalars(
            select(TaskEvent)
            .where(TaskEvent.task_id == UUID(task_id), TaskEvent.seq > after)
            .order_by(TaskEvent.seq)
        )
        return [
            RecordedEvent.model_validate(
                {"task_id": task_id, "seq": row.seq, "actor": row.actor, "at": row.at, "event": row.event}
            )
            for row in rows
        ]

    async def append(self, events: Sequence[RecordedEvent], *, wake: bool = False) -> None:
        """Store all events or none. With ``wake``, a parked task can be taken again at once."""
        task_id, first, last = events[0].task_id, events[0].seq, events[-1].seq
        change: dict[str, Any] = {"version": last}
        for item in events:
            if isinstance(item.event, StatusChanged):
                change["status"] = item.event.status.value
        if wake:
            change |= {"runnable": True, "lease_until": None}
        async with transaction(self._sessions) as session:
            updated = await session.scalar(
                update(Task)
                .where(Task.id == UUID(task_id), Task.version == first - 1)
                .values(change)
                .returning(Task.id)
            )
            if updated is None:
                raise ConcurrentWrite(task_id)
            await session.execute(
                insert(TaskEvent),
                [
                    {
                        "task_id": UUID(task_id),
                        "seq": item.seq,
                        "actor": item.actor,
                        "at": item.at,
                        "event": item.event.model_dump(mode="json"),
                    }
                    for item in events
                ],
            )
        await self._signals.send(task_channel(task_id))
        if wake:
            await self._signals.send(WORK)

    # --- For the owner ---

    async def find(self, owner_id: str, task_id: str) -> OwnedTask | None:
        async with transaction(self._sessions) as session:
            row = await session.scalar(
                select(Task).where(Task.id == UUID(task_id), Task.owner_id == UUID(owner_id))
            )
            return _owned(row) if row else None

    async def owned_by(self, owner_id: str, limit: int) -> Sequence[OwnedTask]:
        """The newest first."""
        async with transaction(self._sessions) as session:
            rows = await session.scalars(
                select(Task)
                .where(Task.owner_id == UUID(owner_id))
                .order_by(Task.created_at.desc(), Task.id)
                .limit(limit)
            )
            return [_owned(row) for row in rows]

    async def count_open(self, owner_id: str) -> int:
        async with transaction(self._sessions) as session:
            query = select(func.count()).where(Task.owner_id == UUID(owner_id), Task.status.not_in(_ENDED))
            return await session.scalar(query) or 0

    async def delete_ended(self, owner_id: str, task_id: str) -> bool:
        """With its events, its trace and everything its agents read and wrote."""
        async with transaction(self._sessions) as session:
            deleted = await session.scalar(
                delete(Task)
                .where(Task.id == UUID(task_id), Task.owner_id == UUID(owner_id), Task.status.in_(_ENDED))
                .returning(Task.id)
            )
        return deleted is not None

    async def version(self, task_id: str) -> int | None:
        """The number of the last event. ``None``: the task was deleted."""
        async with transaction(self._sessions) as session:
            return await session.scalar(select(Task.version).where(Task.id == UUID(task_id)))

    async def of_approval(self, owner_id: str, approval_id: str) -> str | None:
        """The task that waits for this decision."""
        return await self._with_event(
            owner_id,
            TaskEvent.event["kind"].astext == "approval_requested",
            TaskEvent.event["request"]["approval_id"].astext == approval_id,
        )

    async def of_report(self, owner_id: str, report_id: str) -> str | None:
        return await self._with_event(
            owner_id,
            TaskEvent.event["kind"].astext == "report_written",
            TaskEvent.event["report_id"].astext == report_id,
        )

    async def _with_event(self, owner_id: str, *conditions: ColumnElement[bool]) -> str | None:
        async with transaction(self._sessions) as session:
            found = await session.scalar(
                select(TaskEvent.task_id)
                .join(Task, Task.id == TaskEvent.task_id)
                .where(Task.owner_id == UUID(owner_id), *conditions)
                .limit(1)
            )
        return None if found is None else str(found)

    async def used_since(self, owner_id: str, since: datetime) -> Usage:
        """What the calls to the model for this user have used."""
        names = ("input_tokens", "cached_input_tokens", "output_tokens")
        sums = [
            func.coalesce(func.sum(TraceSpanRow.usage[name].astext.cast(BigInteger)), 0) for name in names
        ]
        async with transaction(self._sessions) as session:
            row = (
                await session.execute(
                    select(*sums)
                    .join(Task, Task.id == TraceSpanRow.task_id)
                    .where(
                        Task.owner_id == UUID(owner_id),
                        TraceSpanRow.kind == "model_call",
                        TraceSpanRow.started_at >= since,
                    )
                )
            ).one()
        return Usage(**dict(zip(names, map(int, row), strict=True)))

    # --- Queue ---

    async def claim(self, worker_id: str, lease_s: float) -> ClaimedTask | None:
        waiting = (
            select(Task.id)
            .where(Task.runnable, or_(Task.lease_until.is_(None), Task.lease_until < func.now()))
            .order_by(Task.created_at)
            .limit(1)
            .with_for_update(skip_locked=True)
            .scalar_subquery()
        )
        async with transaction(self._sessions) as session:
            row = (
                await session.execute(
                    update(Task)
                    .where(Task.id == waiting)
                    .values(
                        worker_id=worker_id,
                        lease_until=func.now() + timedelta(seconds=lease_s),
                        attempts=Task.attempts + 1,
                    )
                    .returning(Task.id, Task.attempts)
                )
            ).one_or_none()
        return None if row is None else ClaimedTask(str(row.id), row.attempts)

    async def renew(self, task_id: str, worker_id: str, lease_s: float) -> Lease:
        async with transaction(self._sessions) as session:
            cancel = await session.scalar(
                update(Task)
                .where(Task.id == UUID(task_id), Task.worker_id == worker_id)
                .values(lease_until=func.now() + timedelta(seconds=lease_s))
                .returning(Task.cancel_requested)
            )
        if cancel is None:
            return Lease.LOST
        return Lease.CANCEL_REQUESTED if cancel else Lease.HELD

    async def release(self, task_id: str, worker_id: str, resume_at: datetime | None) -> None:
        async with transaction(self._sessions) as session:
            await session.execute(
                update(Task)
                .where(Task.id == UUID(task_id), Task.worker_id == worker_id)
                .values(runnable=resume_at is not None, lease_until=resume_at, worker_id=None, attempts=0)
            )

    async def ask_to_cancel(self, task_id: str) -> bool:
        """Tell the worker that holds the task to stop. ``False`` means that no worker holds it."""
        async with transaction(self._sessions) as session:
            held = await session.scalar(
                update(Task)
                .where(Task.id == UUID(task_id), Task.worker_id.is_not(None), Task.lease_until > func.now())
                .values(cancel_requested=True)
                .returning(Task.id)
            )
        return held is not None

    async def withdraw(self, task_id: str) -> None:
        """Take a task that has ended out of the queue, whoever ended it."""
        async with transaction(self._sessions) as session:
            await session.execute(
                update(Task)
                .where(Task.id == UUID(task_id), Task.worker_id.is_(None))
                .values(runnable=False, lease_until=None)
            )
