"""Questions, their progress, the trace, and decisions of the user."""

from collections.abc import AsyncIterator, Sequence
from datetime import UTC, date, datetime, timedelta
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import PlainTextResponse
from fastapi.sse import EventSourceResponse, ServerSentEvent
from pydantic import AfterValidator, AwareDatetime, Field

from app.api.access import AccountDep, ContainerDep, LimiterDep, live_connection, session_of, within
from app.api.errors import ApiError, not_found
from app.core.container import Container
from app.core.signals import Signals
from app.database.accounts import SignedIn
from app.database.tasks import OwnedTask
from app.harness.contracts import AgentMessage, TraceSpan
from app.schemas.base import KAZAKHSTAN, Language, NonEmpty, Schema, Sha256
from app.schemas.run import Usage
from app.schemas.state import ENDED, TaskRequest
from app.security.limits import TASKS, Limiter
from app.services.progress import TaskView, follow, view_of_task
from app.services.stores import open_journal, open_tasks
from app.services.tasks import DecisionRefused, TaskService

MOST_OPEN = 5  # tasks of one user that have not ended; each may cost up to its whole budget
_LISTED = 100
_FIRST_DAY = date(1995, 1, 1)  # no act that we cover is older

chat = APIRouter(tags=["tasks"])
tasks = APIRouter(prefix="/tasks", tags=["tasks"])
approvals = APIRouter(prefix="/approvals", tags=["tasks"])


def today() -> date:
    return datetime.now(KAZAKHSTAN).date()


def _possible_day(value: date | None) -> date | None:
    if value is not None and not _FIRST_DAY <= value <= today():
        raise ValueError("a day between 1995 and today")
    return value


AsOf = Annotated[date | None, AfterValidator(_possible_day)]


class Question(Schema):
    text: Annotated[str, Field(min_length=3, max_length=4_000)]
    reply_language: Language
    as_of: AsOf = None  # whose law applies; today without it


class Started(Schema):
    task_id: NonEmpty


async def start(container: Container, limiter: Limiter, account: SignedIn, request: TaskRequest) -> Started:
    await within(limiter, TASKS, account.user_id)
    store = open_tasks(container)
    if await store.count_open(account.user_id) >= MOST_OPEN:
        raise ApiError(429, "too_many_open", f"At most {MOST_OPEN} tasks at once. Wait for one or stop it")
    used = await store.used_since(account.user_id, datetime.now(UTC) - timedelta(days=1))
    if used.units >= container.settings.daily_token_units:
        raise ApiError(429, "daily_limit", "The limit for 24 hours is used up", 3600)
    return Started(task_id=await TaskService(store).create(account.user_id, request))


@chat.post("/chat", status_code=202)
async def ask(body: Question, account: AccountDep, container: ContainerDep, limiter: LimiterDep) -> Started:
    request = TaskRequest(text=body.text, reply_language=body.reply_language, as_of=body.as_of or today())
    return await start(container, limiter, account, request)


async def own_task(task_id: UUID, account: AccountDep, container: ContainerDep) -> OwnedTask:
    task = await open_tasks(container).find(account.user_id, str(task_id))
    if task is None:
        raise not_found()
    return task


TaskDep = Annotated[OwnedTask, Depends(own_task)]


@tasks.get("")
async def all_tasks(
    account: AccountDep, container: ContainerDep, limit: Annotated[int, Query(ge=1, le=_LISTED)] = 50
) -> Sequence[OwnedTask]:
    """The newest first."""
    return await open_tasks(container).owned_by(account.user_id, limit)


@tasks.get("/{task_id}")
async def one_task(task: TaskDep, container: ContainerDep) -> TaskView:
    return view_of_task(task, await open_tasks(container).events(task.task_id))


@tasks.get("/{task_id}/events", response_class=EventSourceResponse, dependencies=[Depends(live_connection)])
async def live(
    request: Request, task: TaskDep, account: AccountDep, container: ContainerDep
) -> AsyncIterator[ServerSentEvent]:
    """The whole task whenever it changes, as ``task`` events. ``end`` says that nothing more will come."""
    signals = Signals(container.redis)
    async for view in follow(open_tasks(container), signals, account.user_id, task.task_id):
        if await session_of(request, container) is None:  # a task can wait for days, a session may end
            return
        yield ServerSentEvent(data=view, event="task", id=str(view.version))
    yield ServerSentEvent(data={}, event="end")


class Trace(Schema):
    spans: tuple[TraceSpan, ...]  # agent runs, model calls, tool calls, with times, tokens and outcomes
    messages: tuple[AgentMessage, ...]  # what the agents told each other
    used: Usage


@tasks.get("/{task_id}/trace")
async def trace(task: TaskDep, container: ContainerDep) -> Trace:
    journal = open_journal(container)
    spans = await journal.spans(task.task_id)
    used = Usage()
    for span in spans:
        used = used.plus(span.usage) if span.kind == "model_call" else used
    return Trace(spans=tuple(spans), messages=tuple(await journal.messages(task.task_id)), used=used)


@tasks.get("/{task_id}/contents/{ref}", response_class=PlainTextResponse)
async def content(task: TaskDep, ref: Sha256, container: ContainerDep) -> str:
    """What an agent or a tool read or wrote, see ``input_ref`` and ``output_ref`` in the trace."""
    text = await open_journal(container).read(task.task_id, ref)
    if text is None:
        raise not_found()
    return text


@tasks.post("/{task_id}/cancel", status_code=202)
async def cancel(task: TaskDep, container: ContainerDep) -> None:
    """The worker stops as soon as it notices. The status then says so."""
    await TaskService(open_tasks(container)).cancel(task.task_id)


@tasks.delete("/{task_id}", status_code=204)
async def delete_task(task: TaskDep, account: AccountDep, container: ContainerDep) -> None:
    """With its report, its trace and everything that the agents read and wrote."""
    if not await open_tasks(container).delete_ended(account.user_id, task.task_id):
        raise ApiError(409, "still_open", "Stop the task first")


class ApprovalView(Schema):
    approval_id: NonEmpty
    task_id: NonEmpty
    summary: NonEmpty
    recipient: str | None
    text: NonEmpty  # exactly what would be sent
    expires_at: AwareDatetime
    decided: bool


@approvals.get("/{approval_id}")
async def one_approval(approval_id: UUID, account: AccountDep, container: ContainerDep) -> ApprovalView:
    store, key = open_tasks(container), str(approval_id)
    if (task_id := await store.of_approval(account.user_id, key)) is None:
        raise not_found()
    state = await store.load(task_id)
    request = state.approvals[key]
    text = await open_journal(container).read(task_id, request.payload_sha256)
    if text is None:
        raise not_found()
    return ApprovalView(
        approval_id=key,
        task_id=task_id,
        summary=request.summary,
        recipient=request.recipient,
        text=text,
        expires_at=request.expires_at,
        decided=key in state.decisions or state.status in ENDED,
    )


class Decision(Schema):
    approved: bool


@approvals.post("/{approval_id}", status_code=204)
async def decide(approval_id: UUID, body: Decision, account: AccountDep, container: ContainerDep) -> None:
    store, key = open_tasks(container), str(approval_id)
    if (task_id := await store.of_approval(account.user_id, key)) is None:
        raise not_found()
    try:
        await TaskService(store).decide(task_id, key, body.approved, account.user_id)
    except DecisionRefused as error:
        raise ApiError(409, "already_decided", "This was decided already, or the time is over") from error
