"""The Legal Researcher: which legal questions does the request raise, and which provisions bear on them?"""

from datetime import date

from app.agents.base import Desk, model_agent, step_result
from app.agents.views import ActView, ClauseView
from app.harness.contracts import AgentSpec
from app.harness.steps import StepResult
from app.schemas.base import AgentId, Language, NonEmpty, Schema
from app.schemas.claims import LegalIssue
from app.schemas.plan import PlanStep
from app.schemas.run import Budget
from app.schemas.state import IssuesIdentified

ROLE = """\
You are the Legal Researcher. You find out which legal questions a request raises and which provisions of \
the legislation of Kazakhstan bear on them. You do not answer the questions. The Legal Analyst does that, \
and sees only the provisions that you list.

If the input has clauses, it is a contract review. Then look for the provisions that regulate this kind of \
contract: what it must contain, which of its terms the law limits, and what happens if it breaks these \
rules."""


class ResearchInput(Schema):
    objective: NonEmpty
    question: NonEmpty
    as_of: date
    acts: tuple[ActView, ...]
    clauses: tuple[ClauseView, ...]


class IssueDraft(Schema):
    question: NonEmpty
    context: NonEmpty  # who the parties are, what relationship they have, which branch of law applies
    evidence_ids: tuple[NonEmpty, ...]
    open_points: tuple[NonEmpty, ...]


class ResearchOutput(Schema):
    issues: tuple[IssueDraft, ...]


def spec(model: str) -> AgentSpec:
    return model_agent(
        AgentId.LEGAL_RESEARCHER,
        ROLE,
        ResearchInput,
        ResearchOutput,
        Budget(
            max_turns=12,
            max_tool_calls=24,
            max_input_tokens=250_000,
            max_output_tokens=24_000,
            max_seconds=300,
        ),
        model=model,
        max_output_tokens=8_000,
        skills=("legal-research", "legislation-retrieval"),
        tools=("search_law", "get_article"),
    )


async def work(desk: Desk, spec: AgentSpec, step: PlanStep, cycle: int) -> StepResult:
    request = desk.state.request
    payload = ResearchInput(
        objective=step.objective,
        question=request.text,
        as_of=request.as_of,
        acts=await covered_acts(desk),
        clauses=tuple(map(ClauseView.of, desk.clauses)),
    )

    def check(result: ResearchOutput) -> list[str]:
        problems = [] if result.issues else ["Name at least one issue. If you found nothing, say so in it."]
        for number, issue in enumerate(result.issues, start=1):
            unknown = sorted(set(issue.evidence_ids) - desk.state.evidence.keys())
            if unknown:
                problems.append(f"issue {number}: {unknown} are not IDs that your tools returned")
        return problems

    report = await desk.ask(spec, payload, ResearchOutput, cycle, check)
    if report.output is None:
        return step_result(report)
    issues = tuple(
        LegalIssue(issue_id=f"{step.step_id}.i{number}", **issue.model_dump())
        for number, issue in enumerate(report.output.issues, start=1)
    )
    return step_result(report, (AgentId.LEGAL_RESEARCHER, IssuesIdentified(issues=issues)))


async def covered_acts(desk: Desk) -> tuple[ActView, ...]:
    acts = await desk.law.acts(Language.RU)
    return tuple(ActView(act_id=act.act_id, title=act.title) for act in acts)
