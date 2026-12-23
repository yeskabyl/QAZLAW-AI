"""Tasks in the real database: queue, leases, approvals, cancelling, crashes and what is stored."""

import asyncio
import json
import logging
import sys
from collections.abc import Awaitable, Callable
from contextlib import suppress
from datetime import timedelta
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import text, update

from app.core.container import Container
from app.core.logs import JsonFormatter
from app.core.signals import WORK, Signals, task_channel
from app.database.journal import PostgresJournal
from app.database.models import Task, User
from app.database.tasks import PostgresTasks
from app.harness.approvals import VALID_FOR, is_approved
from app.harness.session import TaskSession
from app.harness.supervisor import MAX_ATTEMPTS, Supervisor, Workflow
from app.harness.trace import utc_now
from app.ports import ConcurrentWrite, Lease
from app.schemas.approval import ApprovalKind
from app.schemas.run import Budget
from app.schemas.state import RUNTIME, RecordedEvent, StatusChanged, TaskRequest, TaskStatus
from app.security.crypto import Cipher, Unreadable
from app.services.tasks import DecisionRefused, TaskService
from tests.fakes import AMPLE, question
from tests.integration.slow_worker import LEASE_S, ThreeSteps

pytestmark = pytest.mark.asyncio(loop_scope="session")

MARKER = "MARKER-contract-text-91c4"
DONE = StatusChanged(status=TaskStatus.COMPLETED, reason="done")


class Platform:
    """The parts of the harness, connected to the test database."""

    def __init__(self, container: Container) -> None:
        self.container = container
        self.signals = Signals(container.redis)
        self.tasks = PostgresTasks(container.sessions, self.signals)
        self.journal = PostgresJournal(container.sessions, Cipher(container.settings.encryption_key))
        self.service = TaskService(self.tasks)

    async def user(self) -> str:
        user = User(email=f"{uuid4()}@test.invalid", password_hash="x")
        async with self.container.sessions.begin() as session:
            session.add(user)
        return str(user.id)

    async def task(self, request: TaskRequest | None = None) -> str:
        return await self.service.create(await self.user(), request or question())

    def worker(self, workflow: Workflow, name: str = "w1", lease_s: float = 30) -> Supervisor:
        return Supervisor(self.tasks, self.tasks, self.journal, workflow, name, lease_s, renew_every_s=0.05)

    async def status(self, task_id: str) -> TaskStatus:
        return (await self.tasks.load(task_id)).status

    async def row(self, task_id: str) -> Task:
        async with self.container.sessions() as session:
            row = await session.get(Task, task_id)
            assert row is not None
            return row

    async def set(self, task_id: str, **values: object) -> None:
        async with self.container.sessions.begin() as session:
            await session.execute(update(Task).where(Task.id == task_id).values(values))


@pytest.fixture
def platform(container: Container) -> Platform:
    return Platform(container)


class Simple:
    def __init__(self, run: Callable[[TaskSession], Awaitable[None]]) -> None:
        self._run = run

    def budget_for(self, request: TaskRequest) -> Budget:
        return AMPLE

    async def run(self, session: TaskSession) -> None:
        await self._run(session)


async def finish(session: TaskSession) -> None:
    await session.record((RUNTIME, DONE))


async def ask_first(session: TaskSession) -> None:
    allowed = is_approved(session, ApprovalKind.SEND_DOCUMENT, "text", "Send the text", "a provider")
    status = TaskStatus.COMPLETED if allowed else TaskStatus.PARTIAL
    await session.record((RUNTIME, StatusChanged(status=status, reason="done")))


async def hang(_: TaskSession) -> None:
    await asyncio.sleep(3600)


# --- Queue ---


async def test_many_workers_never_take_the_same_task(platform: Platform) -> None:
    created = {await platform.task() for _ in range(12)}
    taken = await asyncio.gather(*(platform.tasks.claim(f"w{number}", 30) for number in range(20)))
    found = [claimed.task_id for claimed in taken if claimed]
    assert (len(found), set(found)) == (12, created)


async def test_the_oldest_task_comes_first(platform: Platform) -> None:
    first, second = await platform.task(), await platform.task()
    await platform.set(second, created_at=utc_now() - timedelta(hours=1))
    claimed = [await platform.tasks.claim("w1", 30) for _ in range(3)]
    assert [item.task_id if item else None for item in claimed] == [second, first, None]


async def test_a_lease_that_ran_out_lets_another_worker_continue(platform: Platform) -> None:
    task_id = await platform.task()
    assert await platform.tasks.claim("w1", 0.1)
    assert await platform.tasks.claim("w2", 30) is None
    await asyncio.sleep(0.2)
    second = await platform.tasks.claim("w2", 30)
    assert second is not None
    assert (second.task_id, second.attempts) == (task_id, 2)
    assert await platform.tasks.renew(task_id, "w1", 30) is Lease.LOST
    await platform.tasks.release(task_id, "w1", resume_at=None)  # too late: it is no longer theirs to give
    assert await platform.tasks.renew(task_id, "w2", 30) is Lease.HELD


async def test_two_writers_cannot_overwrite_each_other(platform: Platform) -> None:
    task_id = await platform.task()
    event = StatusChanged(status=TaskStatus.RUNNING, reason="started")
    recorded = RecordedEvent(task_id=task_id, seq=1, actor=RUNTIME, at=utc_now(), event=event)
    results = await asyncio.gather(
        *(platform.tasks.append([recorded]) for _ in range(2)), return_exceptions=True
    )
    assert {type(result) for result in results} == {type(None), ConcurrentWrite}
    assert len(await platform.tasks.events(task_id)) == 1


# --- How a task leaves a worker ---


async def test_a_task_runs_to_its_end(platform: Platform) -> None:
    task_id = await platform.task()
    worker = platform.worker(ThreeSteps())
    assert await worker.run_next()
    assert await platform.status(task_id) is TaskStatus.COMPLETED
    assert not await worker.run_next()


async def test_a_task_waits_for_a_person_without_a_worker(platform: Platform) -> None:
    task_id = await platform.task()
    worker = platform.worker(Simple(ask_first))
    await worker.run_next()
    state = await platform.tasks.load(task_id)
    assert state.status is TaskStatus.AWAITING_APPROVAL
    assert not await worker.run_next()

    (approval_id,) = state.approvals
    await platform.service.decide(task_id, approval_id, approved=True, user_id="u1")
    assert await worker.run_next()
    assert await platform.status(task_id) is TaskStatus.COMPLETED
    with pytest.raises(DecisionRefused):
        await platform.service.decide(task_id, approval_id, approved=False, user_id="u1")


async def test_a_refusal_lets_the_workflow_end_without_the_action(platform: Platform) -> None:
    task_id = await platform.task()
    worker = platform.worker(Simple(ask_first))
    await worker.run_next()
    (approval_id,) = (await platform.tasks.load(task_id)).approvals
    await platform.service.decide(task_id, approval_id, approved=False, user_id="u1")
    await worker.run_next()
    assert await platform.status(task_id) is TaskStatus.PARTIAL


async def test_a_task_nobody_decides_about_ends_when_the_time_is_up(platform: Platform) -> None:
    task_id = await platform.task()
    worker = platform.worker(Simple(ask_first))
    await worker.run_next()
    (approval_id,) = (await platform.tasks.load(task_id)).approvals
    late = TaskService(platform.tasks, clock=lambda: utc_now() + VALID_FOR + timedelta(minutes=1))
    with pytest.raises(DecisionRefused):
        await late.decide(task_id, approval_id, approved=True, user_id="u1")
    await platform.set(task_id, lease_until=utc_now() - timedelta(seconds=1))
    assert await worker.run_next()
    assert await platform.status(task_id) is TaskStatus.CANCELLED


async def test_a_waiting_task_is_cancelled_at_once(platform: Platform) -> None:
    task_id = await platform.task()
    await platform.service.cancel(task_id)
    assert await platform.status(task_id) is TaskStatus.CANCELLED
    assert not await platform.worker(Simple(finish)).run_next()
    await platform.service.cancel(task_id)  # a second click changes nothing


async def test_cancelling_works_in_the_middle_of_a_run(platform: Platform) -> None:
    task_id = await platform.task()
    workflow = ThreeSteps(hang_at="s2")
    run = asyncio.create_task(platform.worker(workflow).run_next())
    await workflow.hanging.wait()
    await platform.service.cancel(task_id)
    await asyncio.wait_for(run, 5)
    state = await platform.tasks.load(task_id)
    assert (state.status, list(state.finished)) == (TaskStatus.CANCELLED, [("s1", 0)])
    assert (await platform.row(task_id)).runnable is False


async def test_a_worker_that_is_told_to_stop_hands_its_task_back(platform: Platform) -> None:
    task_id = await platform.task()
    workflow = ThreeSteps(hang_at="s2")
    run = asyncio.create_task(platform.worker(workflow).run_next())
    await workflow.hanging.wait()
    run.cancel()
    with pytest.raises(asyncio.CancelledError):
        await run
    successor = ThreeSteps()
    assert await platform.worker(successor, "w2").run_next()
    assert successor.ran == ["s2", "s3"]
    assert await platform.status(task_id) is TaskStatus.COMPLETED


async def test_a_worker_that_lost_its_lease_stops_and_writes_nothing(platform: Platform) -> None:
    task_id = await platform.task()
    run = asyncio.create_task(platform.worker(Simple(hang)).run_next())
    while (await platform.row(task_id)).status != "running":
        await asyncio.sleep(0.02)
    await platform.set(task_id, worker_id="w2")
    before = len(await platform.tasks.events(task_id))
    await asyncio.wait_for(run, 5)
    assert len(await platform.tasks.events(task_id)) == before
    assert (await platform.row(task_id)).worker_id == "w2"


async def test_an_internal_error_fails_the_task_and_not_the_worker(
    platform: Platform, caplog: pytest.LogCaptureFixture
) -> None:
    async def broken(_: TaskSession) -> None:
        raise ValueError(MARKER)

    first, second = await platform.task(), await platform.task()
    with caplog.at_level(logging.INFO):
        assert await platform.worker(Simple(broken)).run_next()
    assert await platform.worker(Simple(finish)).run_next()
    assert [await platform.status(first), await platform.status(second)] == [
        TaskStatus.FAILED,
        TaskStatus.COMPLETED,
    ]
    lines = "".join(JsonFormatter().format(record) for record in caplog.records)
    assert "task_crashed" in lines
    assert MARKER not in lines + str(await platform.tasks.events(first))


async def test_a_task_that_kills_its_workers_is_given_up(platform: Platform) -> None:
    task_id = await platform.task()
    for _ in range(MAX_ATTEMPTS):
        assert await platform.tasks.claim("dead", 0)
    assert await platform.worker(Simple(finish)).run_next()
    assert await platform.status(task_id) is TaskStatus.FAILED


async def test_waiting_and_handing_back_do_not_count_as_failed_attempts(platform: Platform) -> None:
    task_id = await platform.task()
    for _ in range(MAX_ATTEMPTS + 1):
        assert await platform.tasks.claim("w1", 30)
        await platform.tasks.release(task_id, "w1", resume_at=utc_now())
    assert await platform.worker(Simple(finish)).run_next()
    assert await platform.status(task_id) is TaskStatus.COMPLETED


async def test_after_a_killed_worker_only_unfinished_steps_run_again(platform: Platform) -> None:
    task_id = await platform.task()
    victim = await asyncio.create_subprocess_exec(
        sys.executable,
        "-m",
        "tests.integration.slow_worker",
        cwd=Path(__file__).parents[2],
        stdout=asyncio.subprocess.PIPE,
    )
    assert victim.stdout is not None
    try:  # a slow computer needs a while to start another Python
        assert (await asyncio.wait_for(victim.stdout.readline(), 120)).strip() == b"hanging"
    finally:
        with suppress(ProcessLookupError):
            victim.kill()
        await victim.wait()
    assert await platform.status(task_id) is TaskStatus.RUNNING

    successor = ThreeSteps()
    worker = platform.worker(successor, "w2")
    assert not await worker.run_next()  # the dead worker still holds the lease
    await asyncio.sleep(LEASE_S)
    assert await worker.run_next()
    assert successor.ran == ["s2", "s3"]
    state = await platform.tasks.load(task_id)
    assert (state.status, state.used.turns) == (TaskStatus.COMPLETED, 3)


# --- What is stored ---


async def test_content_is_stored_encrypted_and_only_for_its_task(platform: Platform) -> None:
    first, second = await platform.task(), await platform.task()
    ref = await platform.journal.keep(first, MARKER)
    assert await platform.journal.keep(first, MARKER) == ref  # stored once
    assert await platform.journal.read(first, ref) == MARKER
    assert await platform.journal.read(second, ref) is None

    async with platform.container.sessions.begin() as session:
        sealed = await session.scalar(text("SELECT sealed FROM contents"))
        assert MARKER.encode() not in sealed
        await session.execute(text("UPDATE contents SET task_id = :other"), {"other": second})
    with pytest.raises(Unreadable):
        await platform.journal.read(second, ref)


async def test_spans_and_messages_come_back_as_they_were(platform: Platform) -> None:
    task_id = await platform.task()
    await platform.worker(ThreeSteps()).run_next()
    messages = await platform.journal.messages(task_id)
    assert [item.body.kind for item in messages] == ["assignment", "run_result"] * 3
    session = TaskSession(await platform.tasks.load(task_id), platform.tasks, platform.journal, None)  # type: ignore[arg-type]
    async with session.tracer.span("agent_run", "outer") as outer:
        outer.input_ref = await session.tracer.keep("x")
        async with session.tracer.span("tool_call", "inner", parent=outer, attempt=2):
            pass
    spans = {span.name: span for span in await platform.journal.spans(task_id)}
    assert spans["inner"].parent_id == spans["outer"].span_id
    assert (spans["inner"].attempt, spans["outer"].input_ref) == (2, outer.input_ref)


async def test_deleting_a_user_deletes_their_tasks_and_trace(platform: Platform) -> None:
    task_id = await platform.task()
    await platform.worker(ThreeSteps()).run_next()
    await platform.journal.keep(task_id, "x")
    async with platform.container.sessions.begin() as session:
        await session.execute(text("DELETE FROM users"))
        for table in ("tasks", "task_events", "agent_messages", "contents"):
            assert await session.scalar(text(f"SELECT count(*) FROM {table}")) == 0


# --- Signals ---


async def test_a_new_task_wakes_a_waiting_worker(platform: Platform) -> None:
    loop = asyncio.get_running_loop()
    async with platform.signals.listen(WORK) as listener:
        await platform.task()
        started = loop.time()
        await listener.wait(5)
        assert loop.time() - started < 1


async def test_every_event_is_announced(platform: Platform) -> None:
    task_id = await platform.task()
    async with platform.signals.listen(task_channel(task_id)) as listener:
        await platform.service.cancel(task_id)
        started = asyncio.get_running_loop().time()
        await listener.wait(5)
        assert asyncio.get_running_loop().time() - started < 1


async def test_without_redis_everything_still_works_only_slower(
    platform: Platform, caplog: pytest.LogCaptureFixture
) -> None:
    from app.core.container import connect_redis

    dead = Signals(connect_redis("redis://127.0.0.1:1/0"))
    service = TaskService(PostgresTasks(platform.container.sessions, dead))
    with caplog.at_level(logging.WARNING):
        task_id = await service.create(await platform.user(), question())
        await dead.send(WORK)  # so soon after a failure it does not even try, because trying takes seconds
        async with dead.listen(WORK) as listener:
            await listener.wait(0.01)
    assert await platform.worker(Simple(finish)).run_next()
    assert await platform.status(task_id) is TaskStatus.COMPLETED
    events = [json.loads(JsonFormatter().format(record))["event"] for record in caplog.records]
    assert events == ["signal_not_sent", "signal_lost"]
