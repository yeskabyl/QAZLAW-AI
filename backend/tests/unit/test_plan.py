"""A plan from the model runs only if it keeps the guarantees of the pipeline."""

import pytest
from pydantic import ValidationError

from app.schemas.base import AgentId
from app.schemas.plan import MAX_STEPS, ExecutionPlan, PlanStep, TaskType

QUESTION = {
    "search": (AgentId.LEGAL_RESEARCHER, ()),
    "analyse": (AgentId.LEGAL_ANALYST, ("search",)),
    "check": (AgentId.FACT_CHECKER, ("analyse",)),
    "write": (AgentId.LEGAL_WRITER, ("check",)),
}
CONTRACT = {
    "review": (AgentId.CONTRACT_REVIEWER, ()),
    "search": (AgentId.LEGAL_RESEARCHER, ("review",)),
    "comply": (AgentId.COMPLIANCE, ("search",)),
    "check": (AgentId.FACT_CHECKER, ("comply",)),
    "risk": (AgentId.RISK_ANALYST, ("check",)),
    "write": (AgentId.LEGAL_WRITER, ("risk",)),
}

Steps = dict[str, tuple[AgentId, tuple[str, ...]]]


def plan(steps: Steps, task_type: TaskType = TaskType.LEGAL_QUESTION) -> ExecutionPlan:
    return ExecutionPlan(
        task_type=task_type,
        steps=tuple(
            PlanStep(step_id=step_id, agent=agent, objective="test", depends_on=depends_on)
            for step_id, (agent, depends_on) in steps.items()
        ),
    )


def test_the_two_main_workflows_are_valid_plans() -> None:
    assert len(plan(QUESTION).steps) == 4
    assert len(plan(CONTRACT, TaskType.CONTRACT_REVIEW).steps) == 6


@pytest.mark.parametrize(
    ("steps", "message"),
    [
        ({k: v for k, v in QUESTION.items() if k != "write"}, "exactly one fact checking step and one"),
        (QUESTION | {"write": (AgentId.LEGAL_WRITER, ("analyse",))}, "finish before the writing step"),
        (QUESTION | {"late": (AgentId.LEGAL_ANALYST, ("check",))}, "finish before the writing step"),
        (
            QUESTION
            | {"late": (AgentId.LEGAL_ANALYST, ()), "write": (AgentId.LEGAL_WRITER, ("check", "late"))},
            "never be fact checked",
        ),
        (
            QUESTION
            | {"risk": (AgentId.RISK_ANALYST, ()), "write": (AgentId.LEGAL_WRITER, ("check", "risk"))},
            "only on fact-checked findings",
        ),
        (QUESTION | {"search": (AgentId.LEGAL_RESEARCHER, ("write",))}, "circle"),
        (QUESTION | {"search": (AgentId.LEGAL_RESEARCHER, ("nowhere",))}, "unknown steps"),
        (QUESTION | {"search": (AgentId.ORCHESTRATOR, ())}, "not a step"),
        (QUESTION | {f"s{n}": (AgentId.LEGAL_RESEARCHER, ()) for n in range(MAX_STEPS)}, "at most"),
    ],
)
def test_a_plan_cannot_avoid_verification_or_deadlock(steps: Steps, message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        plan(steps)


def test_an_out_of_scope_request_runs_no_agents() -> None:
    assert plan({}, TaskType.OUT_OF_SCOPE).steps == ()
    with pytest.raises(ValidationError):
        plan(QUESTION, TaskType.OUT_OF_SCOPE)
