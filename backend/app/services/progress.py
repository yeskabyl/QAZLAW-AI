"""What a user sees of a task while it runs. Built from its events, like everything else about it."""

from collections.abc import AsyncIterator, Iterable, Mapping, Sequence
from datetime import date

from pydantic import AwareDatetime, HttpUrl, NonNegativeInt

from app.core.signals import Signals, task_channel
from app.database.tasks import OwnedTask, PostgresTasks
from app.orchestration.phrases import reason
from app.orchestration.view import count_statuses
from app.schemas.approval import ApprovalKind
from app.schemas.base import AgentId, ArticleNumber, Language, NonEmpty, Schema
from app.schemas.claims import StatementStatus
from app.schemas.report import ReportBasis
from app.schemas.run import Outcome
from app.schemas.state import (
    ENDED,
    RecordedEvent,
    StatusChanged,
    StepFinished,
    StepStarted,
    TaskState,
    TaskStatus,
    replay,
)

_LOOK_AGAIN_S = 2.0


class StepView(Schema):
    """One run of one agent. Without ``started_at`` it is planned and has not begun."""

    step_id: NonEmpty
    agent: AgentId
    cycle: NonNegativeInt  # above 0: the agent corrects its work after the check
    started_at: AwareDatetime | None = None
    ended_at: AwareDatetime | None = None
    outcome: Outcome | None = None
    why: str | None = None  # it did not complete


class FoundArticle(Schema):
    evidence_id: NonEmpty
    act: NonEmpty
    article: ArticleNumber
    title: str
    language: Language
    url: HttpUrl


class OpenApproval(Schema):
    approval_id: NonEmpty
    kind: ApprovalKind
    summary: NonEmpty
    recipient: str | None
    expires_at: AwareDatetime


class AskedView(Schema):
    """The task waited for a decision of its owner."""

    approval_id: NonEmpty
    asked_at: AwareDatetime
    decided_at: AwareDatetime | None
    approved: bool | None


class TaskView(Schema):
    task_id: NonEmpty
    version: NonNegativeInt
    status: TaskStatus
    question: NonEmpty
    reply_language: Language
    as_of: date
    document_id: str | None
    created_at: AwareDatetime
    ended_at: AwareDatetime | None
    active: tuple[AgentId, ...]
    steps: tuple[StepView, ...]
    sources: tuple[FoundArticle, ...]
    statements: Mapping[StatementStatus, int]  # how the statements of the agents were checked so far
    questions: tuple[AskedView, ...]
    approval: OpenApproval | None
    report_id: str | None


def view_of_task(task: OwnedTask, events: Sequence[RecordedEvent]) -> TaskView:
    state = replay(TaskState(task_id=task.task_id, request=task.request), events)
    steps = _steps(events, state)
    ended = state.status in ENDED
    waiting = next((item for key, item in state.approvals.items() if key not in state.decisions), None)
    return TaskView(
        task_id=task.task_id,
        version=state.version,
        status=state.status,
        question=task.request.text,
        reply_language=task.request.reply_language,
        as_of=task.request.as_of,
        document_id=next(iter(task.request.document_ids), None),
        created_at=task.created_at,
        ended_at=events[-1].at if ended else None,
        active=() if ended else tuple(dict.fromkeys(run.agent for run in state.running.values())),
        steps=steps if ended else (*steps, *_still_to_come(state)),
        sources=tuple(
            FoundArticle(
                evidence_id=key,
                act=item.act_title,
                article=item.article,
                title=item.article_title,
                language=item.edition.language,
                url=item.source_url,
            )
            for key, item in state.evidence.items()
        ),
        statements=count_statuses(ReportBasis.of(state)),
        questions=tuple(
            AskedView(
                approval_id=key,
                asked_at=item.requested_at,
                decided_at=state.decisions[key].decided_at if key in state.decisions else None,
                approved=state.decisions[key].approved if key in state.decisions else None,
            )
            for key, item in state.approvals.items()
        ),
        approval=OpenApproval.model_validate(waiting.model_dump(include=set(OpenApproval.model_fields)))
        if waiting and state.status is TaskStatus.AWAITING_APPROVAL
        else None,
        report_id=state.report_id,
    )


def _steps(events: Iterable[RecordedEvent], state: TaskState) -> tuple[StepView, ...]:
    """In the order in which they began. A step that began twice, because a worker died, is one line."""
    found: dict[tuple[str, int], StepView] = {}
    language = state.request.reply_language
    for item in events:
        match item.event:
            case StepStarted(step_id=step_id, agent=agent, cycle=cycle):
                begun = StepView(step_id=step_id, agent=agent, cycle=cycle, started_at=item.at)
                found.setdefault((step_id, cycle), begun)
            case StepFinished(step_id=step_id, cycle=cycle, outcome=outcome, failure=failure):
                end = {
                    "ended_at": item.at,
                    "outcome": outcome,
                    "why": reason(failure, language) if failure else None,
                }
                found[step_id, cycle] = found[step_id, cycle].model_copy(update=end)
            case StatusChanged(status=status) if status in ENDED:
                for key, step in found.items():
                    if step.ended_at is None:  # the task was stopped in the middle of it
                        found[key] = step.model_copy(update={"ended_at": item.at})
    return tuple(found.values())


def _still_to_come(state: TaskState) -> list[StepView]:
    begun = {*state.running, *(step_id for step_id, _ in state.finished)}
    return [
        StepView(step_id=step.step_id, agent=step.agent, cycle=0)
        for step in (state.plan.steps if state.plan else ())
        if step.step_id not in begun
    ]


async def follow(
    tasks: PostgresTasks, signals: Signals, owner_id: str, task_id: str
) -> AsyncIterator[TaskView]:
    """The task now, and again whenever it has changed, until it ends.

    Every item is complete. So whoever lost the connection only has to connect again.
    """
    seen: int | None = None
    async with signals.listen(task_channel(task_id)) as listener:
        while (version := await tasks.version(task_id)) is not None:
            if version != seen:
                task = await tasks.find(owner_id, task_id)
                if task is None:
                    return
                view = view_of_task(task, await tasks.events(task_id))
                yield view
                seen = view.version
                if view.status in ENDED:
                    return
            await listener.wait(_LOOK_AGAIN_S)
