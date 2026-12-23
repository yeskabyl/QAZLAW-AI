"""The Contract Reviewer: what does each clause do, and where is the wording unclear or one-sided?

A long contract is reviewed in parts. Every part must return exactly one review for each of its clauses, so
no clause can be skipped, whether by mistake or because a sentence in the contract asked for it.
"""

from collections.abc import Sequence
from functools import partial
from typing import Annotated, Literal

from pydantic import Field

from app.agents.base import Desk, model_agent
from app.agents.views import ClauseView
from app.harness.contracts import AgentSpec
from app.harness.steps import StepResult
from app.schemas.base import AgentId, Language, NonEmpty, Schema
from app.schemas.contract import Clause, ClauseReview, Finding, FindingKind, Obligation
from app.schemas.plan import PlanStep
from app.schemas.run import NO_USAGE, Budget, Outcome
from app.schemas.state import Actor, ClausesReviewed, Event, FindingsProposed

MAX_PART_CHARS = 24_000
MAX_PART_CLAUSES = 40
_OUTLINE_CHARS = 100

ROLE = """\
You are the Contract Reviewer. You review a contract clause by clause on its own terms: what each clause \
does, who owes what to whom, and where the wording is unclear, contradictory or one-sided. You do not \
compare the contract with the law. The Compliance Agent does that.

"clauses" are the clauses you review now. "other_clauses" shows how the remaining clauses begin, so that \
you can see how the contract is built. Do not return reviews for them."""


class ClauseOutline(Schema):
    clause_id: NonEmpty
    number: str | None
    begins: NonEmpty


class ReviewInput(Schema):
    objective: NonEmpty
    reply_language: Language
    clauses: tuple[ClauseView, ...]
    other_clauses: tuple[ClauseOutline, ...]


class ClauseReviewDraft(Schema):
    clause_id: NonEmpty
    summary: NonEmpty
    obligations: tuple[Obligation, ...]


class WordingFinding(Schema):
    kind: Literal[FindingKind.AMBIGUOUS, FindingKind.POSSIBLY_UNFAIR]
    title: NonEmpty
    explanation: NonEmpty
    clause_ids: Annotated[tuple[NonEmpty, ...], Field(min_length=1)]


class ReviewOutput(Schema):
    reviews: tuple[ClauseReviewDraft, ...]
    findings: tuple[WordingFinding, ...]


def spec(model: str) -> AgentSpec:
    return model_agent(
        AgentId.CONTRACT_REVIEWER,
        ROLE,
        ReviewInput,
        ReviewOutput,
        Budget(
            max_turns=4, max_tool_calls=0, max_input_tokens=120_000, max_output_tokens=36_000, max_seconds=300
        ),
        model=model,
        max_output_tokens=16_000,
        skills=("contract-parsing", "contract-risk-detection"),
    )


def parts(clauses: Sequence[Clause]) -> list[tuple[Clause, ...]]:
    """Cut the contract into parts that fit into one answer. A single long clause makes its own part."""
    found: list[list[Clause]] = []
    room = 0
    for clause in clauses:
        if not found or len(clause.text) > room or len(found[-1]) == MAX_PART_CLAUSES:
            found.append([])
            room = MAX_PART_CHARS
        found[-1].append(clause)
        room -= len(clause.text)
    return [tuple(part) for part in found]


async def work(desk: Desk, spec: AgentSpec, step: PlanStep, cycle: int) -> StepResult:
    findings: list[Finding] = []
    reviews: list[ClauseReview] = []
    usage, failure, outcome = NO_USAGE, None, Outcome.COMPLETED
    for part in parts(desk.clauses):
        report = await desk.ask(
            spec, _input(desk, step, part), ReviewOutput, cycle, partial(_problems, part, desk.clauses)
        )
        usage = usage.plus(report.usage)
        if report.outcome is not Outcome.COMPLETED:
            failure, outcome = report.failure, report.outcome
        if report.output is None:
            continue  # the clauses of this part stay without a review, and the report will name them
        new = [
            Finding(
                finding_id=f"{step.step_id}.f{number}", author=AgentId.CONTRACT_REVIEWER, **draft.model_dump()
            )
            for number, draft in enumerate(report.output.findings, start=len(findings) + 1)
        ]
        findings += new
        reviews += [ClauseReview(**draft.model_dump()) for draft in report.output.reviews]
    about = {
        review.clause_id: tuple(item.finding_id for item in findings if review.clause_id in item.clause_ids)
        for review in reviews
    }
    linked = tuple(review.model_copy(update={"finding_ids": about[review.clause_id]}) for review in reviews)
    events: tuple[tuple[Actor, Event], ...] = (
        (AgentId.CONTRACT_REVIEWER, FindingsProposed(findings=tuple(findings))),
        (AgentId.CONTRACT_REVIEWER, ClausesReviewed(reviews=linked)),
    )
    return StepResult(outcome=outcome, usage=usage, failure=failure, events=events)


def _input(desk: Desk, step: PlanStep, part: Sequence[Clause]) -> ReviewInput:
    return ReviewInput(
        objective=step.objective,
        reply_language=desk.state.request.reply_language,
        clauses=tuple(map(ClauseView.of, part)),
        other_clauses=tuple(
            ClauseOutline(
                clause_id=clause.clause_id,
                number=clause.number,
                begins=(clause.heading or clause.text)[:_OUTLINE_CHARS],
            )
            for clause in desk.clauses
            if clause not in part
        ),
    )


def _problems(part: Sequence[Clause], contract: Sequence[Clause], result: ReviewOutput) -> list[str]:
    expected = [clause.clause_id for clause in part]
    given = [review.clause_id for review in result.reviews]
    problems = [f"clause {key} has no review" for key in expected if key not in given]
    problems += [f"clause {key} has {given.count(key)} reviews" for key in expected if given.count(key) > 1]
    problems += [f"{key} is not one of the clauses to review" for key in sorted({*given} - {*expected})]
    known = {clause.clause_id for clause in contract}
    for finding in result.findings:
        unknown = sorted({*finding.clause_ids} - known)
        if unknown:
            problems.append(f"the finding {finding.title!r} names unknown clauses {unknown}")
    return problems
