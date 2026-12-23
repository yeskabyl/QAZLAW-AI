"""What the owner sees of a running task."""

from datetime import timedelta

from app.database.tasks import OwnedTask
from app.schemas.approval import ApprovalKind, ApprovalRequest
from app.schemas.base import AgentId, Language
from app.schemas.plan import ExecutionPlan, PlanStep, TaskType
from app.schemas.run import Failure, Outcome, Usage
from app.schemas.state import (
    ApprovalRequested,
    ClaimsProposed,
    ClaimsVerified,
    Event,
    EvidenceFound,
    PlanAccepted,
    StatusChanged,
    StepFinished,
    StepStarted,
    TaskRequest,
    TaskStatus,
)
from app.services.progress import TaskView, view_of_task
from tests.unit.builders import NOW, TODAY, evidence, rule, verdict
from tests.unit.test_state import RUNNING, Actor, recorded

PLAN = ExecutionPlan(
    task_type=TaskType.LEGAL_QUESTION,
    steps=(
        PlanStep(step_id="s1", agent=AgentId.RETRIEVAL, objective="Written by a model"),
        PlanStep(step_id="analysis", agent=AgentId.LEGAL_ANALYST, objective="x", depends_on=("s1",)),
        PlanStep(step_id="check", agent=AgentId.FACT_CHECKER, objective="x", depends_on=("analysis",)),
        PlanStep(step_id="report", agent=AgentId.LEGAL_WRITER, objective="x", depends_on=("check",)),
    ),
)
PLANNED: tuple[Actor, Event] = (AgentId.ORCHESTRATOR, PlanAccepted(plan=PLAN))


def begins(step_id: str, agent: AgentId, cycle: int = 0) -> tuple[Actor, Event]:
    return "runtime", StepStarted(step_id=step_id, agent=agent, cycle=cycle)


def ends(step_id: str, failure: Failure | None = None) -> tuple[Actor, Event]:
    outcome = Outcome.FAILED if failure else Outcome.COMPLETED
    return "runtime", StepFinished(step_id=step_id, cycle=0, outcome=outcome, usage=Usage(), failure=failure)


def seen(*steps: tuple[Actor, Event]) -> TaskView:
    request = TaskRequest(text="How long?", reply_language=Language.EN, as_of=TODAY)
    events = [item.model_copy(update={"at": NOW + timedelta(seconds=item.seq)}) for item in recorded(*steps)]
    status = TaskStatus.QUEUED
    return view_of_task(
        OwnedTask(task_id="t1", request=request, status=status, version=len(events), created_at=NOW), events
    )


def test_the_plan_is_visible_before_its_steps_begin() -> None:
    view = seen(("runtime", RUNNING), PLANNED, begins("s1", AgentId.RETRIEVAL))
    assert view.active == (AgentId.RETRIEVAL,)
    assert [(step.agent, step.started_at is not None) for step in view.steps] == [
        (AgentId.RETRIEVAL, True),
        (AgentId.LEGAL_ANALYST, False),
        (AgentId.FACT_CHECKER, False),
        (AgentId.LEGAL_WRITER, False),
    ]
    assert "Written by a model" not in view.model_dump_json()


def test_a_step_that_a_second_worker_repeats_is_one_line() -> None:
    search = begins("s1", AgentId.RETRIEVAL)
    view = seen(("runtime", RUNNING), PLANNED, search, search, ends("s1"))
    [step] = [step for step in view.steps if step.agent is AgentId.RETRIEVAL]
    assert step.started_at == NOW + timedelta(seconds=3)
    assert step.ended_at == NOW + timedelta(seconds=5)


def test_a_failed_step_says_why_in_the_language_of_the_answer() -> None:
    view = seen(
        ("runtime", RUNNING),
        PLANNED,
        begins("s1", AgentId.RETRIEVAL),
        ends("s1", Failure.TIMEOUT),
    )
    assert view.steps[0].outcome is Outcome.FAILED
    assert view.steps[0].why
    assert view.steps[0].why.isascii()


def test_nothing_is_active_or_planned_after_the_end() -> None:
    view = seen(
        ("runtime", RUNNING),
        PLANNED,
        begins("s1", AgentId.RETRIEVAL),
        ("runtime", StatusChanged(status=TaskStatus.CANCELLED, reason="asked")),
    )
    assert (view.active, view.ended_at) == ((), NOW + timedelta(seconds=4))
    assert [(step.agent, step.ended_at) for step in view.steps] == [(AgentId.RETRIEVAL, view.ended_at)]


def test_statements_are_counted_by_what_the_check_said() -> None:
    claim, unchecked = rule("c1"), rule("c2")
    view = seen(
        ("runtime", RUNNING),
        (AgentId.RETRIEVAL, EvidenceFound(evidence=(evidence(),))),
        (AgentId.LEGAL_ANALYST, ClaimsProposed(claims=(claim, unchecked))),
        (AgentId.FACT_CHECKER, ClaimsVerified(verifications=(verdict(claim),))),
    )
    assert {str(status): count for status, count in view.statements.items() if count} == {
        "verified_fact": 1,
        "unconfirmed": 1,
    }
    assert [(source.act, source.article) for source in view.sources] == [("Invented act for tests", "36")]


def test_a_request_for_approval_is_shown_only_while_the_task_waits() -> None:
    request = ApprovalRequest(
        approval_id="a1",
        kind=ApprovalKind.SEND_DOCUMENT,
        summary="Send it?",
        recipient="Somebody",
        payload_sha256="b" * 64,
        requested_at=NOW,
        expires_at=NOW + timedelta(days=1),
    )
    asked: tuple[Actor, Event] = ("runtime", ApprovalRequested(request=request))
    waits: tuple[Actor, Event] = (
        "runtime",
        StatusChanged(status=TaskStatus.AWAITING_APPROVAL, reason="asked"),
    )
    stopped: tuple[Actor, Event] = ("runtime", StatusChanged(status=TaskStatus.CANCELLED, reason="asked"))
    waiting = seen(("runtime", RUNNING), asked, waits)
    assert waiting.approval
    assert (waiting.approval.approval_id, waiting.approval.recipient) == ("a1", "Somebody")
    after = seen(("runtime", RUNNING), asked, waits, stopped)
    assert after.approval is None
    assert [(item.approval_id, item.approved) for item in after.questions] == [("a1", None)]
