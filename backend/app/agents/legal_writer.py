"""The Legal Writer: put what survived the checks into words a layperson can use.

The rules of the final gate are also given to the runtime as this agent's check. So a text that breaks one
goes back to the writer at once, together with the reasons. The workflow runs the gate again before it
publishes anything.
"""

from datetime import date
from typing import Annotated, Literal

from pydantic import Field

from app.agents.base import Desk, model_agent
from app.harness.contracts import AgentSpec
from app.harness.runtime import RunReport
from app.schemas.base import AgentId, Language, NonEmpty, Schema
from app.schemas.claims import ClaimKind, ClaimVerification, StatementStatus
from app.schemas.contract import Confidence, FindingKind, RiskLevel
from app.schemas.legal import CitationProblem
from app.schemas.plan import PlanStep
from app.schemas.report import ReportBasis, ReportBlock, ReportSection, SectionKind, report_problems
from app.schemas.run import Budget
from app.schemas.state import TaskState

ROLE = """\
You are the Legal Writer. You turn checked claims into a report for the person who asked. You add no law, \
no facts and no conclusions of your own. If the claims do not say it, the report does not say it either."""


class ClaimToReport(Schema):
    claim_id: NonEmpty
    text: NonEmpty
    status: StatementStatus
    doubt: str | None = None  # why it is not confirmed


class RatedFinding(Schema):
    finding_id: NonEmpty
    kind: FindingKind
    title: NonEmpty
    explanation: NonEmpty
    status: StatementStatus
    clauses: tuple[str, ...]  # clause numbers as printed in the contract
    claim_ids: tuple[NonEmpty, ...]
    level: RiskLevel | None = None
    confidence: Confidence | None = None
    consequence: str | None = None
    lawyer_question: str | None = None


class WritingInput(Schema):
    objective: NonEmpty
    question: NonEmpty
    reply_language: Language
    as_of: date
    claims: tuple[ClaimToReport, ...]
    findings: tuple[RatedFinding, ...]
    open_points: tuple[NonEmpty, ...]


class BlockDraft(Schema):
    text: NonEmpty
    claim_ids: tuple[NonEmpty, ...]
    finding_ids: tuple[NonEmpty, ...]


class SectionDraft(Schema):
    kind: Literal[
        SectionKind.ANSWER,
        SectionKind.APPLICABLE_LAW,
        SectionKind.ANALYSIS,
        SectionKind.RISKS,
        SectionKind.LIMITATIONS,
        SectionKind.LAWYER_REVIEW,
    ]
    blocks: Annotated[tuple[BlockDraft, ...], Field(min_length=1)]


class WritingOutput(Schema):
    sections: tuple[SectionDraft, ...]


def spec(model: str) -> AgentSpec:
    return model_agent(
        AgentId.LEGAL_WRITER,
        ROLE,
        WritingInput,
        WritingOutput,
        Budget(
            max_turns=4, max_tool_calls=0, max_input_tokens=120_000, max_output_tokens=36_000, max_seconds=300
        ),
        model=model,
        max_output_tokens=12_000,
        skills=("legal-report-generation",),
    )


async def write(desk: Desk, spec: AgentSpec, step: PlanStep, cycle: int) -> RunReport[WritingOutput]:
    """The draft of the report. The workflow decides what is published."""
    basis = ReportBasis.of(desk.state)
    return await desk.ask(
        spec,
        writing_input(desk, step, basis),
        WritingOutput,
        cycle,
        lambda draft: report_problems(to_sections(draft), basis),
    )


def to_sections(draft: WritingOutput) -> tuple[ReportSection, ...]:
    return tuple(
        ReportSection(
            kind=section.kind, blocks=tuple(ReportBlock(**block.model_dump()) for block in section.blocks)
        )
        for section in draft.sections
    )


def writing_input(desk: Desk, step: PlanStep, basis: ReportBasis) -> WritingInput:
    state = desk.state
    numbers = {clause.clause_id: clause.number or clause.clause_id for clause in desk.clauses}
    findings = []
    for key, item in state.findings.items():
        if basis.findings[key] is StatementStatus.REJECTED:
            continue
        risk = state.risks.get(key)
        rating = (
            risk.model_dump(include={"level", "confidence", "consequence", "lawyer_question"}) if risk else {}
        )
        findings.append(
            RatedFinding(
                finding_id=key,
                kind=item.kind,
                title=item.title,
                explanation=item.explanation,
                status=basis.findings[key],
                clauses=tuple(numbers[clause_id] for clause_id in item.clause_ids),
                claim_ids=item.claim_ids,
                **rating,
            )
        )
    return WritingInput(
        objective=step.objective,
        question=state.request.text,
        reply_language=state.request.reply_language,
        as_of=state.request.as_of,
        claims=tuple(
            ClaimToReport(
                claim_id=key,
                text=claim.text,
                status=basis.claims[key],
                doubt=doubt(state, key) if basis.claims[key] is StatementStatus.UNCONFIRMED else None,
            )
            for key, claim in state.claims.items()
            if basis.claims[key] is not StatementStatus.REJECTED
        ),
        findings=tuple(findings),
        open_points=tuple(point for issue in state.issues.values() for point in issue.open_points),
    )


_DOUBTS = {
    CitationProblem.CURRENCY_UNCONFIRMED: "our copy of the law cannot confirm that this text applied then",
    CitationProblem.NOT_IN_FORCE: "the provision was not in force on that date",
    CitationProblem.UNOFFICIAL_LANGUAGE: "the quote comes from an unofficial translation",
}


def doubt(state: TaskState, claim_id: str) -> str:
    """Why a claim is not confirmed, in words for the writer. The page shows the same reasons as labels."""
    claim, verdict = state.claims[claim_id], state.verifications.get(claim_id)
    reasons = list(_verdict_doubts(state, verdict)) if verdict else []
    if not verdict and claim.kind in (ClaimKind.LEGAL_RULE, ClaimKind.INTERPRETATION):
        reasons.append("it was not checked")
    if not reasons:
        reasons.append("it builds on a claim that is not confirmed")
    return "; ".join(reasons)


def _verdict_doubts(state: TaskState, verdict: ClaimVerification) -> dict[str, None]:
    problems = [problem for check in verdict.citation_checks for problem in check.problems]
    found = dict.fromkeys(_DOUBTS[problem] for problem in problems if problem in _DOUBTS)
    if verdict.support is None or verdict.support.value != "supported":
        found[verdict.reason] = None
    for other in verdict.conflicts_with:
        found[f"another claim says the opposite: {state.claims[other].text}"] = None
    return found
