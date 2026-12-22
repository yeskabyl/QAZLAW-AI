"""The execution plan. A model proposes it; this module decides whether it may run."""

from enum import StrEnum
from graphlib import CycleError, TopologicalSorter
from typing import Self

from pydantic import model_validator

from app.schemas.base import AgentId, NonEmpty, Schema

MAX_STEPS = 12


class TaskType(StrEnum):
    LEGAL_QUESTION = "legal_question"
    CONTRACT_REVIEW = "contract_review"
    PROVISION_COMPARISON = "provision_comparison"
    OUT_OF_SCOPE = "out_of_scope"


class PlanStep(Schema):
    step_id: NonEmpty
    agent: AgentId
    objective: NonEmpty
    depends_on: tuple[NonEmpty, ...] = ()


_MAKES_CLAIMS = {AgentId.LEGAL_ANALYST, AgentId.COMPLIANCE}


class ExecutionPlan(Schema):
    """A valid plan always ends in fact checking and then writing. The model cannot plan around that."""

    task_type: TaskType
    steps: tuple[PlanStep, ...] = ()

    @model_validator(mode="after")
    def _may_run(self) -> Self:
        if self.task_type is TaskType.OUT_OF_SCOPE:
            if self.steps:
                raise ValueError("an out-of-scope request gets a fixed reply and runs no agents")
            return self
        if len(self.steps) > MAX_STEPS:
            raise ValueError(f"a plan has at most {MAX_STEPS} steps")

        agent_of = {step.step_id: step.agent for step in self.steps}
        if len(agent_of) != len(self.steps):
            raise ValueError("step IDs must be unique")
        if AgentId.ORCHESTRATOR in agent_of.values():
            raise ValueError("the orchestrator runs the plan and is not a step in it")

        before = self.steps_before()
        checkers = [step_id for step_id, agent in agent_of.items() if agent is AgentId.FACT_CHECKER]
        writers = [step_id for step_id, agent in agent_of.items() if agent is AgentId.LEGAL_WRITER]
        if len(checkers) != 1 or len(writers) != 1:
            raise ValueError("a plan needs exactly one fact checking step and one writing step")
        checker, writer = checkers[0], writers[0]
        if before[writer] != agent_of.keys() - {writer}:
            raise ValueError("every step must finish before the writing step")
        for step_id, agent in agent_of.items():
            if agent in _MAKES_CLAIMS and step_id not in before[checker]:
                raise ValueError(f"step {step_id} makes claims that would never be fact checked")
            if agent is AgentId.RISK_ANALYST and checker not in before[step_id]:
                raise ValueError("risks are assessed only on fact-checked findings")
        return self

    def steps_before(self) -> dict[str, set[str]]:
        """For each step, all steps that must finish before it, directly or through others."""
        parents = {step.step_id: set(step.depends_on) for step in self.steps}
        unknown = {parent for group in parents.values() for parent in group} - parents.keys()
        if unknown:
            raise ValueError(f"steps depend on unknown steps: {sorted(unknown)}")
        try:
            order = list(TopologicalSorter(parents).static_order())
        except CycleError as error:
            raise ValueError(f"steps wait for each other in a circle: {error.args[1]}") from error
        before: dict[str, set[str]] = {}
        for step_id in order:
            before[step_id] = parents[step_id].union(*(before[parent] for parent in parents[step_id]))
        return before
