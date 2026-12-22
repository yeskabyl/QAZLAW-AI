"""Taking tasks from the queue and seeing each one through to a defined end.

A task leaves a worker in one of five ways: it ends, it waits for a person, the user cancels it, the worker
stops and hands it back, or the lease is lost. Only the last one writes nothing, because by then another
worker may already be working on the task.
"""

import asyncio
import logging
import time
from contextlib import suppress
from datetime import datetime
from typing import Protocol

from app.harness.approvals import ApprovalNeeded
from app.harness.limits import Meter
from app.harness.session import TaskSession
from app.harness.trace import Clock, utc_now
from app.ports import (
    ClaimedTask,
    ConcurrentWrite,
    Journal,
    Lease,
    StoreUnavailable,
    TaskQueue,
    TaskStore,
)
from app.schemas.run import Budget
from app.schemas.state import RUNTIME, ApprovalRequested, StatusChanged, TaskRequest, TaskStatus

log = logging.getLogger(__name__)

MAX_ATTEMPTS = 3
_UNFINISHED = {TaskStatus.QUEUED, TaskStatus.RUNNING, TaskStatus.AWAITING_APPROVAL}


class Workflow(Protocol):
    def budget_for(self, request: TaskRequest) -> Budget: ...

    async def run(self, session: TaskSession) -> None:
        """Bring a running task to its end and record that end. May raise ``ApprovalNeeded``."""
        ...


class Supervisor:
    def __init__(
        self,
        store: TaskStore,
        queue: TaskQueue,
        journal: Journal,
        workflow: Workflow,
        worker_id: str,
        lease_s: float = 30,
        renew_every_s: float = 2,
        clock: Clock = utc_now,
    ) -> None:
        self._store = store
        self._queue = queue
        self._journal = journal
        self._workflow = workflow
        self._worker_id = worker_id
        self._lease_s = lease_s
        self._renew_every_s = renew_every_s
        self._clock = clock

    async def run_next(self) -> bool:
        """Take one task and run it. ``False`` means that no task was waiting."""
        claimed = await self._queue.claim(self._worker_id, self._lease_s)
        if claimed is None:
            return False
        started = time.monotonic()
        job = asyncio.create_task(self._work(claimed))
        lease = Lease.HELD
        try:
            lease = await self._keep_lease(claimed.task_id, job)
        finally:
            # Also reached when this worker is told to stop.
            job.cancel()
            with suppress(asyncio.CancelledError, Exception):
                await job
            await self._settle(claimed.task_id, job, lease)
            duration = round((time.monotonic() - started) * 1000)
            log.info("task_left", extra={"task_id": claimed.task_id, "duration_ms": duration})
        return True

    async def _keep_lease(self, task_id: str, job: asyncio.Task[datetime | None]) -> Lease:
        """Renew the lease until the job is done or has to stop."""
        renewed = time.monotonic()
        while True:
            await asyncio.wait({job}, timeout=self._renew_every_s)
            if job.done():
                return Lease.HELD
            try:
                lease = await self._queue.renew(task_id, self._worker_id, self._lease_s)
            except StoreUnavailable:
                log.warning("lease_not_renewed", extra={"task_id": task_id})
                if time.monotonic() - renewed > self._lease_s:
                    return Lease.LOST
                continue
            if lease is not Lease.HELD:
                return lease
            renewed = time.monotonic()

    async def _settle(self, task_id: str, job: asyncio.Task[datetime | None], lease: Lease) -> None:
        """Leave the task in a defined state after the job has ended, for whatever reason."""
        error = None if job.cancelled() else job.exception()
        if not job.cancelled() and error is None:
            await self._queue.release(task_id, self._worker_id, resume_at=job.result())
        elif lease is Lease.LOST or isinstance(error, ConcurrentWrite):
            log.warning("lease_lost", extra={"task_id": task_id})
        elif isinstance(error, StoreUnavailable):
            # Keep the lease. When it runs out, a worker tries again from the last finished step.
            log.warning("task_interrupted", extra={"task_id": task_id})
        elif lease is Lease.CANCEL_REQUESTED:
            await self._end(task_id, TaskStatus.CANCELLED, "cancelled by the user")
        elif job.cancelled():
            await self._queue.release(task_id, self._worker_id, resume_at=self._clock())
            log.info("task_handed_back", extra={"task_id": task_id})
        else:
            log.error("task_crashed", exc_info=error, extra={"task_id": task_id})
            await self._end(task_id, TaskStatus.FAILED, "an internal error")

    async def _work(self, claimed: ClaimedTask) -> datetime | None:
        """Run the task. Returns when it may be taken again, or ``None`` if it has ended."""
        state = await self._store.load(claimed.task_id)
        if state.status not in _UNFINISHED:
            return None
        meter = Meter(self._workflow.budget_for(state.request), used=state.used)
        session = TaskSession(state, self._store, self._journal, meter, self._clock)
        if claimed.attempts > MAX_ATTEMPTS:
            reason = f"a worker stopped unexpectedly {MAX_ATTEMPTS} times during this task"
            await session.record((RUNTIME, StatusChanged(status=TaskStatus.FAILED, reason=reason)))
            return None
        if state.status is TaskStatus.AWAITING_APPROVAL:
            # Taken without a decision, so the time to decide has run out.
            reason = "nobody decided about the approval in time"
            await session.record((RUNTIME, StatusChanged(status=TaskStatus.CANCELLED, reason=reason)))
            return None
        if state.status is TaskStatus.QUEUED:
            started = StatusChanged(status=TaskStatus.RUNNING, reason="a worker started")
            await session.record((RUNTIME, started))
        try:
            await self._workflow.run(session)
        except ApprovalNeeded as needed:
            request = needed.request
            waiting = StatusChanged(status=TaskStatus.AWAITING_APPROVAL, reason=request.kind.value)
            if request.approval_id in session.state.approvals:
                await session.record((RUNTIME, waiting))
            else:
                await session.record((RUNTIME, ApprovalRequested(request=request)), (RUNTIME, waiting))
            return request.expires_at
        if session.state.status in _UNFINISHED:
            raise RuntimeError("the workflow returned without ending the task")
        return None

    async def _end(self, task_id: str, status: TaskStatus, reason: str) -> None:
        """Record an end that the workflow did not record itself. The state is read again because the
        interrupted work may have stored an event after this process last saw the state."""
        state = await self._store.load(task_id)
        if state.status in _UNFINISHED:
            meter = Meter(self._workflow.budget_for(state.request))
            session = TaskSession(state, self._store, self._journal, meter, self._clock)
            await session.record((RUNTIME, StatusChanged(status=status, reason=reason)))
        await self._queue.release(task_id, self._worker_id, resume_at=None)
