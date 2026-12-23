"""What all agents have in common.

Each agent is a module with a role, an input, an output and a function ``work``. That function takes its
input from the state, runs the model, and turns the draft that comes back into events. IDs, authors,
revisions and labels are added here in code, so a model never decides them.
"""

from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel

from app.agents.views import EvidenceView, evidence_views
from app.harness.contracts import AgentSpec, Condition, ModelProfile
from app.harness.runtime import AgentRuntime, RunReport
from app.harness.session import TaskSession
from app.harness.steps import StepResult
from app.ports import LawIndex
from app.schemas.base import AgentId
from app.schemas.claims import LegalIssue
from app.schemas.contract import Clause, ParsedContract
from app.schemas.plan import PlanStep
from app.schemas.run import Budget
from app.schemas.state import Actor, Event, TaskState


@dataclass(frozen=True)
class Desk:
    """What lies on an agent's desk: the task, the contract if there is one, and the services it may use."""

    session: TaskSession
    runtime: AgentRuntime
    law: LawIndex
    contract: ParsedContract | None = None  # with personal data already masked

    @property
    def state(self) -> TaskState:
        return self.session.state

    @property
    def clauses(self) -> tuple[Clause, ...]:
        return self.contract.clauses if self.contract else ()

    def conditions(self, cycle: int) -> frozenset[Condition]:
        """Which skills apply. Known before the run, so instructions never change in the middle of it."""
        found = {Condition.REWORK} if cycle else set()
        if self.state.plan is not None:
            found.add(Condition(self.state.plan.task_type.value))
        return frozenset(found)

    async def ask[Out: BaseModel](
        self,
        spec: AgentSpec,
        payload: BaseModel,
        output: type[Out],
        cycle: int,
        check: Callable[[Out], Sequence[str]],
    ) -> RunReport[Out]:
        return await self.runtime.run(spec, payload, output, self.session, self.conditions(cycle), check)


def model_agent(
    agent_id: AgentId,
    role: str,
    input_model: type[BaseModel],
    output_model: type[BaseModel],
    budget: Budget,
    model: str,
    max_output_tokens: int,
    effort: Literal["low", "medium", "high"] = "medium",
    skills: Iterable[str] = (),
    tools: Iterable[str] = (),
) -> AgentSpec:
    return AgentSpec(
        agent_id=agent_id,
        role=role,
        model=ModelProfile(model=model, effort=effort, max_output_tokens=max_output_tokens),
        skills=frozenset(skills),
        tools=frozenset(tools),
        input_model=input_model,
        output_model=output_model,
        budget=budget,
        reads_untrusted=True,  # every model agent reads the user's words, a contract or a downloaded text
    )


def step_result(report: RunReport[BaseModel], *events: tuple[Actor, Event]) -> StepResult:
    return StepResult(outcome=report.outcome, usage=report.usage, failure=report.failure, events=events)


def evidence_for(
    state: TaskState, step: PlanStep, cited: Iterable[str] = ()
) -> tuple[tuple[EvidenceView, ...], tuple[str, ...]]:
    """The articles for a step that writes claims, and the IDs of those that did not fit.

    ``cited`` comes first. It can hold IDs that do not exist, because claims are also sent back for that.
    """
    found = [evidence_id for issue in issues_before(state, step) for evidence_id in issue.evidence_ids]
    known = [evidence_id for evidence_id in (*cited, *found) if evidence_id in state.evidence]
    return evidence_views(state.evidence, known, state.request.as_of)


def issues_before(state: TaskState, step: PlanStep) -> tuple[LegalIssue, ...]:
    """The issues found by the steps that this step builds on."""
    earlier = state.plan.steps_before()[step.step_id] if state.plan else set()
    return tuple(issue for key, issue in state.issues.items() if key.split(".")[0] in earlier)
