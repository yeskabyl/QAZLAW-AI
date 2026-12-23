"""The state of one user task.

State is never edited in place. Every change is an event, only certain agents may write each kind of
event, and the current state is what you get by applying the events in order. The same event list is
the execution trace, the source for live progress in the browser, and the way to resume after a crash.
"""

from collections.abc import Iterable, Mapping
from datetime import date
from enum import StrEnum
from typing import Annotated, Literal, Self

from pydantic import AwareDatetime, Field, PositiveInt, model_validator

from app.schemas.approval import ApprovalDecision, ApprovalRequest
from app.schemas.base import MAX_REWORK_CYCLES, AgentId, Language, NonEmpty, Schema
from app.schemas.claims import Claim, ClaimVerification, LegalIssue
from app.schemas.contract import ClauseReview, Finding, ParseWarning, RiskAssessment
from app.schemas.legal import Evidence
from app.schemas.plan import ExecutionPlan
from app.schemas.run import Failure, Outcome, Usage


class TaskStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    AWAITING_APPROVAL = "awaiting_approval"
    COMPLETED = "completed"
    PARTIAL = "partial"  # finished, but a limit was reached or something could not be verified
    FAILED = "failed"
    CANCELLED = "cancelled"


_NEXT: Mapping[TaskStatus, frozenset[TaskStatus]] = {
    TaskStatus.QUEUED: frozenset({TaskStatus.RUNNING, TaskStatus.CANCELLED, TaskStatus.FAILED}),
    TaskStatus.RUNNING: frozenset(
        {
            TaskStatus.AWAITING_APPROVAL,
            TaskStatus.COMPLETED,
            TaskStatus.PARTIAL,
            TaskStatus.FAILED,
            TaskStatus.CANCELLED,
        }
    ),
    TaskStatus.AWAITING_APPROVAL: frozenset({TaskStatus.RUNNING, TaskStatus.CANCELLED, TaskStatus.FAILED}),
}


ENDED = frozenset(TaskStatus) - _NEXT.keys()


class TaskRequest(Schema):
    text: NonEmpty
    reply_language: Language
    as_of: date  # the date whose law applies; today unless the user or the contract says otherwise
    document_ids: tuple[NonEmpty, ...] = ()


class StatusChanged(Schema):
    kind: Literal["status_changed"] = "status_changed"
    status: TaskStatus
    reason: NonEmpty


class PlanAccepted(Schema):
    kind: Literal["plan_accepted"] = "plan_accepted"
    plan: ExecutionPlan


Cycle = Annotated[int, Field(ge=0, le=MAX_REWORK_CYCLES)]  # 0 is the first run, 1 and 2 are rework

# Work outside the plan: reading a contract, making the plan, and the plain search that needs no model.
UNPLANNED_STEPS: Mapping[str, AgentId] = {
    "parse": AgentId.CONTRACT_REVIEWER,
    "plan": AgentId.ORCHESTRATOR,
    "search": AgentId.RETRIEVAL,
}


class StepStarted(Schema):
    kind: Literal["step_started"] = "step_started"
    step_id: NonEmpty
    agent: AgentId
    cycle: Cycle = 0


class StepFinished(Schema):
    """Stored together with everything the step produced, so a resumed task never repeats the step."""

    kind: Literal["step_finished"] = "step_finished"
    step_id: NonEmpty
    cycle: Cycle = 0
    outcome: Outcome
    failure: Failure | None = None
    usage: Usage = Usage()

    @model_validator(mode="after")
    def _explains_a_bad_outcome(self) -> Self:
        if (self.outcome is Outcome.COMPLETED) != (self.failure is None):
            raise ValueError("a step gives a failure exactly when it did not complete")
        return self


class EvidenceFound(Schema):
    kind: Literal["evidence_found"] = "evidence_found"
    evidence: tuple[Evidence, ...]


class IssuesIdentified(Schema):
    kind: Literal["issues_identified"] = "issues_identified"
    issues: tuple[LegalIssue, ...]


class ClaimsProposed(Schema):
    kind: Literal["claims_proposed"] = "claims_proposed"
    claims: tuple[Claim, ...]


class ContractParsed(Schema):
    """Which clauses the parser found. No text: ``contract_ref`` leads to the encrypted, masked contract."""

    kind: Literal["contract_parsed"] = "contract_parsed"
    document_id: NonEmpty
    contract_ref: NonEmpty
    clause_ids: tuple[NonEmpty, ...]
    warnings: tuple[ParseWarning, ...] = ()


class ClausesReviewed(Schema):
    kind: Literal["clauses_reviewed"] = "clauses_reviewed"
    reviews: tuple[ClauseReview, ...]


class FindingsProposed(Schema):
    kind: Literal["findings_proposed"] = "findings_proposed"
    findings: tuple[Finding, ...]


class ClaimsVerified(Schema):
    kind: Literal["claims_verified"] = "claims_verified"
    verifications: tuple[ClaimVerification, ...]


class RisksAssessed(Schema):
    kind: Literal["risks_assessed"] = "risks_assessed"
    risks: tuple[RiskAssessment, ...]


class ReportWritten(Schema):
    kind: Literal["report_written"] = "report_written"
    report_id: NonEmpty


class ApprovalRequested(Schema):
    kind: Literal["approval_requested"] = "approval_requested"
    request: ApprovalRequest


class ApprovalDecided(Schema):
    kind: Literal["approval_decided"] = "approval_decided"
    decision: ApprovalDecision


Event = Annotated[
    StatusChanged
    | ApprovalRequested
    | ApprovalDecided
    | PlanAccepted
    | StepStarted
    | StepFinished
    | EvidenceFound
    | IssuesIdentified
    | ClaimsProposed
    | ContractParsed
    | FindingsProposed
    | ClausesReviewed
    | ClaimsVerified
    | RisksAssessed
    | ReportWritten,
    Field(discriminator="kind"),
]

RUNTIME: Literal["runtime"] = "runtime"
type Actor = AgentId | Literal["runtime"]

# Who may write what. An agent cannot mark its own claims as verified, even by mistake.
WRITERS: Mapping[str, frozenset[str]] = {
    "status_changed": frozenset({RUNTIME}),
    "approval_requested": frozenset({RUNTIME}),
    "approval_decided": frozenset({RUNTIME}),  # on behalf of the signed-in user, through the API
    "plan_accepted": frozenset({AgentId.ORCHESTRATOR}),
    "step_started": frozenset({RUNTIME}),
    "step_finished": frozenset({RUNTIME}),
    "evidence_found": frozenset({AgentId.RETRIEVAL}),
    "issues_identified": frozenset({AgentId.LEGAL_RESEARCHER}),
    "claims_proposed": frozenset({AgentId.LEGAL_ANALYST, AgentId.COMPLIANCE}),
    "contract_parsed": frozenset({AgentId.CONTRACT_REVIEWER}),
    "clauses_reviewed": frozenset({AgentId.CONTRACT_REVIEWER}),
    "findings_proposed": frozenset({AgentId.CONTRACT_REVIEWER, AgentId.COMPLIANCE}),
    "claims_verified": frozenset({AgentId.FACT_CHECKER}),
    "risks_assessed": frozenset({AgentId.RISK_ANALYST}),
    # The orchestrator writes a report only from fixed texts, checked claims and found articles.
    "report_written": frozenset({AgentId.LEGAL_WRITER, AgentId.ORCHESTRATOR}),
}


class RecordedEvent(Schema):
    task_id: NonEmpty
    seq: PositiveInt
    actor: Actor
    at: AwareDatetime
    event: Event

    @model_validator(mode="after")
    def _actor_may_write_this(self) -> Self:
        if self.actor not in WRITERS[self.event.kind]:
            raise ValueError(f"{self.actor} may not write {self.event.kind}")
        if isinstance(self.event, ClaimsProposed | FindingsProposed):
            items = self.event.claims if isinstance(self.event, ClaimsProposed) else self.event.findings
            if any(item.author != self.actor for item in items):
                raise ValueError(f"{self.actor} may only write under its own name")
        return self


def _require(known: Mapping[str, object], used: Iterable[str], what: str) -> None:
    unknown = sorted(set(used) - known.keys())
    if unknown:
        raise ValueError(f"unknown {what}: {unknown}")


def _by_id[T](items: Iterable[T], key: str) -> dict[str, T]:
    """Index items by ID. A repeated ID is an error, because one of the two would silently disappear."""
    found: dict[str, T] = {}
    for item in items:
        item_id: str = getattr(item, key)
        if item_id in found:
            raise ValueError(f"{key} {item_id} appears twice")
        found[item_id] = item
    return found


class TaskState(Schema):
    task_id: NonEmpty
    request: TaskRequest
    status: TaskStatus = TaskStatus.QUEUED
    version: int = 0  # the last event applied; a writer must name the version it read
    plan: ExecutionPlan | None = None
    running: Mapping[str, StepStarted] = Field(default_factory=dict)  # by step ID
    finished: Mapping[tuple[str, int], StepFinished] = Field(default_factory=dict)  # by step ID and cycle
    approvals: Mapping[str, ApprovalRequest] = Field(default_factory=dict)
    decisions: Mapping[str, ApprovalDecision] = Field(default_factory=dict)
    evidence: Mapping[str, Evidence] = Field(default_factory=dict)
    issues: Mapping[str, LegalIssue] = Field(default_factory=dict)
    claims: Mapping[str, Claim] = Field(default_factory=dict)
    contract_ref: str | None = None
    clause_ids: tuple[str, ...] = ()
    parse_warnings: tuple[ParseWarning, ...] = ()
    clause_reviews: Mapping[str, ClauseReview] = Field(default_factory=dict)
    findings: Mapping[str, Finding] = Field(default_factory=dict)
    verifications: Mapping[str, ClaimVerification] = Field(default_factory=dict)
    risks: Mapping[str, RiskAssessment] = Field(default_factory=dict)
    report_id: str | None = None

    @property
    def unreviewed_clauses(self) -> tuple[str, ...]:
        """Clauses the reviewer said nothing about. A contract review is not complete while any remain."""
        return tuple(clause_id for clause_id in self.clause_ids if clause_id not in self.clause_reviews)

    @property
    def used(self) -> Usage:
        """What all finished steps together have used."""
        total = Usage()
        for step in self.finished.values():
            total = total.plus(step.usage)
        return total

    def _agent_of(self, step_id: str) -> AgentId | None:
        for step in self.plan.steps if self.plan else ():
            if step.step_id == step_id:
                return step.agent
        return UNPLANNED_STEPS.get(step_id)

    def apply(self, recorded: RecordedEvent) -> "TaskState":
        """Return the state after one more event. Raises ValueError if the event cannot follow."""
        if recorded.task_id != self.task_id:
            raise ValueError("the event belongs to another task")
        if recorded.seq != self.version + 1:
            raise ValueError(f"expected event {self.version + 1}, got {recorded.seq}")
        if self.status not in _NEXT:
            raise ValueError(f"the task is already {self.status}")

        change: dict[str, object]
        match recorded.event:
            case StatusChanged(status=status):
                if status not in _NEXT[self.status]:
                    raise ValueError(f"a {self.status} task cannot become {status}")
                change = {"status": status}
            case ApprovalRequested(request=request):
                if request.approval_id in self.approvals:
                    raise ValueError("an approval ID cannot be reused")
                change = {"approvals": {**self.approvals, request.approval_id: request}}
            case ApprovalDecided(decision=decision):
                if decision.approval_id not in self.approvals or decision.approval_id in self.decisions:
                    raise ValueError("this approval was not requested or is already decided")
                change = {"decisions": {**self.decisions, decision.approval_id: decision}}
            case PlanAccepted(plan=plan):
                if self.plan is not None:
                    raise ValueError("the plan is already fixed")
                if clash := {step.step_id for step in plan.steps} & UNPLANNED_STEPS.keys():
                    raise ValueError(f"reserved step IDs: {sorted(clash)}")
                change = {"plan": plan}
            case StepStarted(step_id=step_id, agent=agent, cycle=cycle) as started:
                # Starting a running step again is allowed: that is how a task continues after a crash.
                if self._agent_of(step_id) is not agent:
                    raise ValueError(f"step {step_id} is not a step of {agent}")
                if (step_id, cycle) in self.finished:
                    raise ValueError(f"step {step_id} is already finished")
                change = {"running": {**self.running, step_id: started}}
            case StepFinished(step_id=step_id, cycle=cycle) as finished:
                current_run = self.running.get(step_id)
                if current_run is None or current_run.cycle != cycle:
                    raise ValueError(f"step {step_id} is not running")
                change = {
                    "running": {key: run for key, run in self.running.items() if key != step_id},
                    "finished": {**self.finished, (step_id, cycle): finished},
                }
            case EvidenceFound(evidence=items):
                new = _by_id(items, "evidence_id")
                for key, item in new.items():
                    known = self.evidence.get(key, item)
                    if (known.edition, known.article, known.text) != (item.edition, item.article, item.text):
                        raise ValueError("evidence cannot be replaced once it is recorded")
                # Two searches side by side may find the same article. The first record of it stays.
                change = {"evidence": {**new, **self.evidence}}
            case IssuesIdentified(issues=issues):
                _require(self.evidence, (key for issue in issues for key in issue.evidence_ids), "evidence")
                change = {"issues": {**self.issues, **_by_id(issues, "issue_id")}}
            case ClaimsProposed(claims=claims):
                for claim in claims:
                    current = self.claims.get(claim.claim_id)
                    if claim.revision != (current.revision + 1 if current else 1):
                        raise ValueError(f"claim {claim.claim_id} skips or repeats a revision")
                    if current and current.author is not claim.author:
                        raise ValueError(f"claim {claim.claim_id} belongs to {current.author}")
                change = {"claims": {**self.claims, **_by_id(claims, "claim_id")}}
            case ContractParsed(contract_ref=contract_ref, clause_ids=clause_ids, warnings=warnings):
                if len({*self.clause_ids, *clause_ids}) != len(self.clause_ids) + len(clause_ids):
                    raise ValueError("clause IDs must be unique within a task")
                change = {
                    "contract_ref": contract_ref,
                    "clause_ids": self.clause_ids + clause_ids,
                    "parse_warnings": self.parse_warnings + warnings,
                }
            case ClausesReviewed(reviews=reviews):
                clauses = dict.fromkeys(self.clause_ids)
                _require(clauses, (review.clause_id for review in reviews), "clauses")
                _require(self.findings, (key for review in reviews for key in review.finding_ids), "findings")
                change = {"clause_reviews": {**self.clause_reviews, **_by_id(reviews, "clause_id")}}
            case FindingsProposed(findings=findings):
                _require(self.claims, (key for item in findings for key in item.claim_ids), "claims")
                clauses = dict.fromkeys(self.clause_ids)
                _require(clauses, (key for item in findings for key in item.clause_ids), "clauses")
                change = {"findings": {**self.findings, **_by_id(findings, "finding_id")}}
            case ClaimsVerified(verifications=verifications):
                _require(self.claims, (item.claim_id for item in verifications), "claims")
                change = {"verifications": {**self.verifications, **_by_id(verifications, "claim_id")}}
            case RisksAssessed(risks=risks):
                _require(self.findings, (risk.finding_id for risk in risks), "findings")
                change = {"risks": {**self.risks, **_by_id(risks, "finding_id")}}
            case ReportWritten(report_id=report_id):
                change = {"report_id": report_id}
        return self.model_copy(update={**change, "version": recorded.seq})


def replay(initial: TaskState, events: Iterable[RecordedEvent]) -> TaskState:
    state = initial
    for event in events:
        state = state.apply(event)
    return state
