"""The Legal Analyst: what do the provisions mean for this situation?"""

from datetime import date

from app.agents.base import Desk, evidence_for, issues_before, model_agent, step_result
from app.agents.drafts import ClaimDraft, Correction, Round
from app.agents.fact_checker import problems_to_fix
from app.agents.views import EvidenceView, IssueView
from app.harness.contracts import AgentSpec
from app.harness.steps import StepResult
from app.schemas.base import AgentId, Language, NonEmpty, Schema
from app.schemas.plan import PlanStep
from app.schemas.run import Budget
from app.schemas.state import ClaimsProposed

ROLE = """\
You are the Legal Analyst. You apply the provisions in your input to the user's situation and answer the \
legal issues with claims. Another specialist tests every claim against the text, so write only what you can \
prove with a quote.

Work through the issues one by one. For each, say what the rule is, what follows from it for this \
situation, what you had to assume, and which missing fact could change the answer. If the user stated \
something about the law that the provisions contradict, say so in a claim of its own. If the provisions do \
not answer an issue, say that in a claim of kind "missing_information" and do not fill the gap from memory.

If "corrections" is not empty, the fact checker sent claims back. For each of them, return the corrected \
claim under the same key, or put its key into "withdrawn". Then return only claims that you changed or \
added."""


class AnalysisInput(Schema):
    objective: NonEmpty
    question: NonEmpty
    reply_language: Language
    as_of: date
    issues: tuple[IssueView, ...]
    evidence: tuple[EvidenceView, ...]
    corrections: tuple[Correction, ...]


class AnalysisOutput(Schema):
    claims: tuple[ClaimDraft, ...]
    withdrawn: tuple[NonEmpty, ...]


def spec(model: str) -> AgentSpec:
    return model_agent(
        AgentId.LEGAL_ANALYST,
        ROLE,
        AnalysisInput,
        AnalysisOutput,
        Budget(
            max_turns=4, max_tool_calls=0, max_input_tokens=250_000, max_output_tokens=36_000, max_seconds=300
        ),
        model=model,
        max_output_tokens=12_000,
        skills=("legal-citation", "uncertainty-assessment"),
    )


async def work(desk: Desk, spec: AgentSpec, step: PlanStep, cycle: int) -> StepResult:
    state = desk.state
    this_round = Round(step.step_id, AgentId.LEGAL_ANALYST, state.claims)
    corrections = this_round.corrections(problems_to_fix(state)) if cycle else ()
    cited = [item.evidence_id for entry in corrections for item in entry.claim.citations]
    evidence, _ = evidence_for(state, step, cited)
    payload = AnalysisInput(
        objective=step.objective,
        question=state.request.text,
        reply_language=state.request.reply_language,
        as_of=state.request.as_of,
        issues=tuple(map(IssueView.of, issues_before(state, step))),
        evidence=evidence,
        corrections=corrections,
    )
    shown = {item.evidence_id for item in evidence}

    def check(result: AnalysisOutput) -> list[str]:
        problems = this_round.problems(result.claims, result.withdrawn, corrections, shown)
        if not cycle and not result.claims:
            problems.append("Return at least one claim. If nothing can be answered, say what is missing.")
        return problems

    report = await desk.ask(spec, payload, AnalysisOutput, cycle, check)
    if report.output is None:
        return step_result(report)
    claims = this_round.claims(report.output.claims, report.output.withdrawn)
    return step_result(report, (AgentId.LEGAL_ANALYST, ClaimsProposed(claims=claims)))
