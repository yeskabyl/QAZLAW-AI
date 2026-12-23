"""Shared state changes only through permitted, ordered events."""

from datetime import timedelta
from typing import Literal

import pytest
from pydantic import ValidationError

from app.schemas.approval import ApprovalDecision, ApprovalKind, ApprovalRequest
from app.schemas.base import AgentId, Language
from app.schemas.claims import LegalIssue, StatementStatus, classify
from app.schemas.contract import ClauseReview, Finding, FindingKind
from app.schemas.plan import ExecutionPlan, PlanStep, TaskType
from app.schemas.run import Failure, Outcome, Usage
from app.schemas.state import (
    ApprovalDecided,
    ApprovalRequested,
    ClaimsProposed,
    ClaimsVerified,
    ClausesReviewed,
    ContractParsed,
    Event,
    EvidenceFound,
    FindingsProposed,
    IssuesIdentified,
    PlanAccepted,
    RecordedEvent,
    StatusChanged,
    StepFinished,
    StepStarted,
    TaskRequest,
    TaskState,
    TaskStatus,
    replay,
)
from tests.unit.builders import NOW, TODAY, evidence, rule, verdict

Actor = AgentId | Literal["runtime"]

RUNNING = StatusChanged(status=TaskStatus.RUNNING, reason="started")


def recorded(*steps: tuple[Actor, Event]) -> list[RecordedEvent]:
    return [
        RecordedEvent(task_id="t1", seq=seq, actor=actor, at=NOW, event=event)
        for seq, (actor, event) in enumerate(steps, start=1)
    ]


def run(*steps: tuple[Actor, Event]) -> TaskState:
    request = TaskRequest(text="How long may a review period be?", reply_language=Language.RU, as_of=TODAY)
    return replay(TaskState(task_id="t1", request=request), recorded(*steps))


def test_replaying_the_events_rebuilds_the_state() -> None:
    claim = rule()
    state = run(
        ("runtime", RUNNING),
        (AgentId.RETRIEVAL, EvidenceFound(evidence=(evidence(),))),
        (AgentId.LEGAL_ANALYST, ClaimsProposed(claims=(claim,))),
        (AgentId.FACT_CHECKER, ClaimsVerified(verifications=(verdict(claim),))),
        ("runtime", StatusChanged(status=TaskStatus.COMPLETED, reason="done")),
    )
    assert (state.version, state.status) == (5, TaskStatus.COMPLETED)
    assert classify(state.claims.values(), state.verifications) == {"c1": StatementStatus.VERIFIED_FACT}


@pytest.mark.parametrize(
    ("actor", "event"),
    [
        (AgentId.LEGAL_ANALYST, ClaimsVerified(verifications=(verdict(rule()),))),
        (AgentId.LEGAL_ANALYST, EvidenceFound(evidence=(evidence(),))),
        (AgentId.COMPLIANCE, ClaimsProposed(claims=(rule(),))),  # the claim names the analyst as author
        (AgentId.ORCHESTRATOR, StatusChanged(status=TaskStatus.COMPLETED, reason="done")),
    ],
    ids=["verify-own-claim", "invent-evidence", "write-as-another", "declare-done"],
)
def test_an_agent_cannot_write_what_is_not_its_own(actor: AgentId, event: Event) -> None:
    with pytest.raises(ValidationError, match="may"):
        recorded((actor, event))


def test_reworked_claims_need_a_new_revision_and_a_new_verdict() -> None:
    first, second = rule(revision=1), rule(revision=2)
    start: list[tuple[Actor, Event]] = [
        (AgentId.LEGAL_ANALYST, ClaimsProposed(claims=(first,))),
        (AgentId.FACT_CHECKER, ClaimsVerified(verifications=(verdict(first),))),
    ]
    state = run(*start, (AgentId.LEGAL_ANALYST, ClaimsProposed(claims=(second,))))
    assert classify(state.claims.values(), state.verifications) == {"c1": StatementStatus.UNCONFIRMED}
    with pytest.raises(ValueError, match="revision"):
        run(*start, (AgentId.LEGAL_ANALYST, ClaimsProposed(claims=(first,))))


def test_recorded_evidence_cannot_be_replaced() -> None:
    changed = evidence(text="Different words under the same ID.")
    with pytest.raises(ValueError, match="cannot be replaced"):
        run(
            (AgentId.RETRIEVAL, EvidenceFound(evidence=(evidence(),))),
            (AgentId.RETRIEVAL, EvidenceFound(evidence=(changed,))),
        )


def test_one_event_cannot_contain_the_same_id_twice() -> None:
    different = evidence(text="Different words under the same ID.")
    with pytest.raises(ValueError, match="appears twice"):
        run((AgentId.RETRIEVAL, EvidenceFound(evidence=(evidence(), different))))


def test_the_first_record_of_an_article_stays_when_two_searches_find_it() -> None:
    later = evidence(status_checked_at=NOW + timedelta(hours=1))
    state = run(
        (AgentId.RETRIEVAL, EvidenceFound(evidence=(evidence(),))),
        (AgentId.RETRIEVAL, EvidenceFound(evidence=(later,))),
    )
    assert state.evidence["e1"].status_checked_at == NOW


def test_the_researcher_can_only_point_to_retrieved_evidence() -> None:
    issue = LegalIssue(issue_id="i1", question="How long?", evidence_ids=("e1",))
    with pytest.raises(ValueError, match="unknown evidence"):
        run((AgentId.LEGAL_RESEARCHER, IssuesIdentified(issues=(issue,))))


def test_a_skipped_clause_stays_visible() -> None:
    parsed = ContractParsed(document_id="d1", contract_ref="r1", clause_ids=("d1:1", "d1:2"))
    vague = Finding(
        finding_id="f1",
        author=AgentId.CONTRACT_REVIEWER,
        kind=FindingKind.AMBIGUOUS,
        title="No deadline",
        explanation="The clause sets no deadline.",
        clause_ids=("d1:1",),
    )
    first = ClauseReview(clause_id="d1:1", summary="Delivery", finding_ids=("f1",))
    reviewer = AgentId.CONTRACT_REVIEWER

    state = run(
        (reviewer, parsed),
        (reviewer, FindingsProposed(findings=(vague,))),
        (reviewer, ClausesReviewed(reviews=(first,))),
    )
    assert state.unreviewed_clauses == ("d1:2",)

    for event in (FindingsProposed(findings=(vague,)), ClausesReviewed(reviews=(first,))):
        with pytest.raises(ValueError, match="unknown clauses"):
            run((reviewer, event))
    with pytest.raises(ValueError, match="unique"):
        run((reviewer, parsed), (reviewer, parsed))


def test_events_cannot_be_skipped_or_follow_the_end() -> None:
    first, second = recorded(("runtime", RUNNING), ("runtime", RUNNING))
    with pytest.raises(ValueError, match="expected event 1"):
        run().apply(second)
    with pytest.raises(ValueError, match="cannot become"):
        run().apply(first).apply(second)
    with pytest.raises(ValueError, match="already cancelled"):
        run(("runtime", StatusChanged(status=TaskStatus.CANCELLED, reason="user")), ("runtime", RUNNING))


def test_an_approval_is_asked_once_and_decided_once() -> None:
    asked = ApprovalRequested(
        request=ApprovalRequest(
            approval_id="a1",
            kind=ApprovalKind.SEND_DOCUMENT,
            summary="Send the masked contract text to the model provider",
            recipient="Anthropic",
            payload_sha256="b" * 64,
            requested_at=NOW,
            expires_at=NOW + timedelta(hours=1),
        )
    )
    answered = ApprovalDecided(
        decision=ApprovalDecision(approval_id="a1", approved=True, decided_by="user-1", decided_at=NOW)
    )
    assert run(("runtime", asked), ("runtime", answered)).decisions["a1"].approved
    invalid: list[list[tuple[Actor, Event]]] = [
        [("runtime", answered)],
        [("runtime", asked), ("runtime", answered), ("runtime", answered)],
    ]
    for steps in invalid:
        with pytest.raises(ValueError, match="not requested or is already decided"):
            run(*steps)


PLAN = ExecutionPlan(
    task_type=TaskType.LEGAL_QUESTION,
    steps=(
        PlanStep(step_id="s1", agent=AgentId.LEGAL_ANALYST, objective="analyse"),
        PlanStep(step_id="s2", agent=AgentId.FACT_CHECKER, objective="check", depends_on=("s1",)),
        PlanStep(step_id="s3", agent=AgentId.LEGAL_WRITER, objective="write", depends_on=("s1", "s2")),
    ),
)
PLANNED: list[tuple[Actor, Event]] = [
    ("runtime", RUNNING),
    ("runtime", StepStarted(step_id="plan", agent=AgentId.ORCHESTRATOR)),
    (AgentId.ORCHESTRATOR, PlanAccepted(plan=PLAN)),
    (
        "runtime",
        StepFinished(step_id="plan", outcome=Outcome.COMPLETED, usage=Usage(turns=1, input_tokens=10)),
    ),
]
START = StepStarted(step_id="s1", agent=AgentId.LEGAL_ANALYST)
DONE = StepFinished(step_id="s1", outcome=Outcome.COMPLETED, usage=Usage(turns=2, input_tokens=30))


def test_steps_are_started_and_finished_and_their_usage_adds_up() -> None:
    again = StepStarted(step_id="s1", agent=AgentId.LEGAL_ANALYST, cycle=1)
    state = run(*PLANNED, ("runtime", START), ("runtime", START), ("runtime", DONE), ("runtime", again))
    assert state.finished.keys() == {("plan", 0), ("s1", 0)}
    assert state.running == {"s1": again}
    assert state.used == Usage(turns=3, input_tokens=40)


@pytest.mark.parametrize(
    ("event", "message"),
    [
        (StepStarted(step_id="s9", agent=AgentId.LEGAL_ANALYST), "not a step of"),
        (StepStarted(step_id="s1", agent=AgentId.COMPLIANCE), "not a step of"),
        (StepFinished(step_id="s2", outcome=Outcome.COMPLETED), "not running"),
        (StepStarted(step_id="plan", agent=AgentId.ORCHESTRATOR), "already finished"),
    ],
    ids=["unplanned", "wrong-agent", "not-started", "twice"],
)
def test_steps_follow_the_plan(event: Event, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        run(*PLANNED, ("runtime", event))


def test_a_plan_cannot_take_a_reserved_step_id() -> None:
    steps = tuple(
        step.model_copy(update={"step_id": "search"} if step.step_id == "s1" else {"depends_on": ("search",)})
        for step in PLAN.steps[:2]
    )
    writer = PlanStep(step_id="s3", agent=AgentId.LEGAL_WRITER, objective="w", depends_on=("search", "s2"))
    clashing = ExecutionPlan(task_type=TaskType.LEGAL_QUESTION, steps=(*steps, writer))
    with pytest.raises(ValueError, match="reserved"):
        run(("runtime", RUNNING), (AgentId.ORCHESTRATOR, PlanAccepted(plan=clashing)))


def test_an_unfinished_step_says_why() -> None:
    with pytest.raises(ValidationError):
        StepFinished(step_id="s1", outcome=Outcome.CAPPED)
    with pytest.raises(ValidationError):
        StepFinished(step_id="s1", outcome=Outcome.COMPLETED, failure=Failure.TIMEOUT)
