"""The Risk Analyst: how bad is each finding, how sure are we, and what should a lawyer look at?"""

from app.agents.base import Desk, model_agent, step_result
from app.agents.views import ClauseView
from app.harness.contracts import AgentSpec
from app.harness.steps import StepResult
from app.schemas.base import AgentId, Language, NonEmpty, Schema
from app.schemas.claims import StatementStatus, classify
from app.schemas.contract import Finding, FindingKind, RiskAssessment, finding_status
from app.schemas.plan import PlanStep
from app.schemas.run import Budget, Outcome
from app.schemas.state import RisksAssessed, TaskState

ROLE = """\
You are the Risk Analyst. You rate the findings of a contract review for the person who asked for it. You \
do not add findings and you do not change them.

Rate every finding exactly once. "level" says how much harm the clause can do if it is used as written:
- critical: loss of the main purpose of the contract, of a home, a job or a business, or a serious breach \
of law.
- high: a large loss of money or of an important right.
- medium: a noticeable loss, or a dispute that is likely.
- low: a small disadvantage.
- informational: worth knowing, no harm expected.

"confidence" says how sure this rating is, and does not depend on the level. It is low if the legal basis \
is "unconfirmed" or if the rating depends on facts you do not have. Explain it in "confidence_reason". \
"consequence" says what can happen in practice, and to whom. For every critical or high risk and for every \
low confidence, "lawyer_question" holds one concrete question for a lawyer."""


class CheckedStatement(Schema):
    text: NonEmpty
    status: StatementStatus


class FindingToRate(Schema):
    finding_id: NonEmpty
    kind: FindingKind
    title: NonEmpty
    explanation: NonEmpty
    clauses: tuple[ClauseView, ...]
    legal_basis: tuple[CheckedStatement, ...]


class RiskInput(Schema):
    objective: NonEmpty
    reply_language: Language
    findings: tuple[FindingToRate, ...]


class RiskOutput(Schema):
    risks: tuple[RiskAssessment, ...]


def spec(model: str) -> AgentSpec:
    return model_agent(
        AgentId.RISK_ANALYST,
        ROLE,
        RiskInput,
        RiskOutput,
        Budget(
            max_turns=4, max_tool_calls=0, max_input_tokens=120_000, max_output_tokens=24_000, max_seconds=240
        ),
        model=model,
        max_output_tokens=12_000,
        skills=("uncertainty-assessment",),
    )


def findings_to_rate(state: TaskState) -> tuple[Finding, ...]:
    """Findings whose legal basis survived the fact check."""
    status = classify(state.claims.values(), state.verifications)
    return tuple(
        item
        for item in state.findings.values()
        if finding_status(item, status) is not StatementStatus.REJECTED
    )


async def work(desk: Desk, spec: AgentSpec, step: PlanStep, cycle: int) -> StepResult:
    state = desk.state
    findings = findings_to_rate(state)
    if not findings:
        return StepResult(outcome=Outcome.COMPLETED)
    status = classify(state.claims.values(), state.verifications)
    clauses = {clause.clause_id: ClauseView.of(clause) for clause in desk.clauses}
    payload = RiskInput(
        objective=step.objective,
        reply_language=state.request.reply_language,
        findings=tuple(
            FindingToRate(
                finding_id=item.finding_id,
                kind=item.kind,
                title=item.title,
                explanation=item.explanation,
                clauses=tuple(clauses[key] for key in item.clause_ids),
                legal_basis=tuple(
                    CheckedStatement(text=state.claims[key].text, status=status[key])
                    for key in item.claim_ids
                ),
            )
            for item in findings
        ),
    )
    expected = [item.finding_id for item in findings]

    def check(result: RiskOutput) -> list[str]:
        given = [item.finding_id for item in result.risks]
        problems = [f"finding {key} is not rated" for key in expected if key not in given]
        problems += [
            f"finding {key} is rated {given.count(key)} times" for key in {*given} if given.count(key) > 1
        ]
        problems += [f"{key} is not one of the findings" for key in sorted({*given} - {*expected})]
        return problems

    report = await desk.ask(spec, payload, RiskOutput, cycle, check)
    if report.output is None:
        return step_result(report)
    return step_result(report, (AgentId.RISK_ANALYST, RisksAssessed(risks=report.output.risks)))
