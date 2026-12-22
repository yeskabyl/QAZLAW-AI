"""The Orchestrator's model part: what kind of request is this, and who has to work on it?

Everything after that is code in ``app/orchestration``: running the plan, deciding on another round and
publishing. A plan that breaks a rule goes back to the model once. Then a built-in plan is used.
"""

from typing import Literal

from pydantic import ValidationError

from app.agents.base import Desk, model_agent
from app.harness.contracts import AgentSpec, RetryPolicy
from app.harness.steps import StepResult
from app.harness.tools import describe
from app.schemas.base import AgentId, Language, NonEmpty, Schema
from app.schemas.plan import ExecutionPlan, PlanStep, TaskType
from app.schemas.run import Budget
from app.schemas.state import PlanAccepted

ROLE = """\
You are the Orchestrator. You decide what kind of request this is, which specialists work on it and in \
which order. You do not answer the request yourself.

Kinds of request:
- legal_question: a question about the law of Kazakhstan. This includes questions that describe a private \
situation, that are unclear, or that contain a wrong statement about the law.
- provision_comparison: the user wants two or more provisions compared with each other.
- contract_review: a document was uploaded. Choose this if, and only if, "documents" is not empty.
- out_of_scope: the request has nothing to do with the law of Kazakhstan, or it asks the system to act, for \
example to send a letter, sign something or file a claim. Give no steps.

Specialists:
- legal_researcher finds the legal issues and the provisions that bear on them.
- legal_analyst applies the provisions to the situation. It needs a legal_researcher before it.
- contract_reviewer reviews every clause of a contract on its own terms. It needs nobody before it.
- compliance compares the clauses with the provisions. It needs a legal_researcher before it.
- fact_checker checks all claims. Use exactly one, after every legal_analyst and compliance step.
- risk_analyst rates the findings of a contract review, after the fact_checker and the contract_reviewer.
- legal_writer writes the report. Use exactly one, as the last step, after all others.

A question needs at least legal_researcher, legal_analyst, fact_checker and legal_writer. A contract review \
needs contract_reviewer, legal_researcher, compliance, fact_checker, risk_analyst and legal_writer.

Use more than one legal_researcher only for questions that have nothing to do with each other. Let steps \
depend only on steps whose results they need, so that the others can run side by side. The objective of a \
step is one sentence that says what to find out. Do not add facts or law to it."""


class DocumentView(Schema):
    """What the Orchestrator learns about an uploaded contract: its size, not its content."""

    clauses: int
    languages: tuple[Language, ...]


class RoutingInput(Schema):
    question: NonEmpty
    documents: tuple[DocumentView, ...]


class StepDraft(Schema):
    step_id: NonEmpty
    agent: Literal[
        AgentId.LEGAL_RESEARCHER,
        AgentId.LEGAL_ANALYST,
        AgentId.CONTRACT_REVIEWER,
        AgentId.COMPLIANCE,
        AgentId.FACT_CHECKER,
        AgentId.RISK_ANALYST,
        AgentId.LEGAL_WRITER,
    ]
    objective: NonEmpty
    depends_on: tuple[NonEmpty, ...]


class RoutingOutput(Schema):
    task_type: TaskType
    reason: NonEmpty
    steps: tuple[StepDraft, ...]


def spec(model: str) -> AgentSpec:
    return model_agent(
        AgentId.ORCHESTRATOR,
        ROLE,
        RoutingInput,
        RoutingOutput,
        Budget(
            max_turns=3, max_tool_calls=0, max_input_tokens=30_000, max_output_tokens=9_000, max_seconds=90
        ),
        model=model,
        max_output_tokens=4_000,
        effort="low",
    ).model_copy(update={"retry": RetryPolicy(max_attempts=2)})


async def work(desk: Desk, spec: AgentSpec, step: PlanStep, cycle: int) -> StepResult:
    contract = desk.contract
    is_contract = contract is not None
    documents = (
        (DocumentView(clauses=len(contract.clauses), languages=contract.languages),) if contract else ()
    )
    payload = RoutingInput(question=desk.state.request.text, documents=documents)
    report = await desk.ask(
        spec, payload, RoutingOutput, cycle, lambda draft: draft_problems(draft, is_contract)
    )
    plan = to_plan(report.output) if report.output else standard_plan(is_contract)
    return StepResult(
        outcome=report.outcome,
        usage=report.usage,
        failure=report.failure,
        events=((AgentId.ORCHESTRATOR, PlanAccepted(plan=plan)),),
    )


def draft_problems(draft: RoutingOutput, is_contract: bool) -> list[str]:
    try:
        plan = ExecutionPlan.model_validate(draft.model_dump(include={"task_type", "steps"}))
    except ValidationError as error:
        return describe(error)
    return plan_problems(plan, is_contract)


def to_plan(draft: RoutingOutput) -> ExecutionPlan:
    """Rename the steps to s1, s2 and so on. The IDs of claims and findings are built from these names."""
    names = {step.step_id: f"s{number}" for number, step in enumerate(draft.steps, start=1)}
    steps = tuple(
        PlanStep(
            step_id=names[step.step_id],
            agent=step.agent,
            objective=step.objective,
            depends_on=tuple(names[parent] for parent in step.depends_on),
        )
        for step in draft.steps
    )
    return ExecutionPlan(task_type=draft.task_type, steps=steps)


_NEEDED = {
    TaskType.LEGAL_QUESTION: {AgentId.LEGAL_RESEARCHER, AgentId.LEGAL_ANALYST},
    TaskType.PROVISION_COMPARISON: {AgentId.LEGAL_RESEARCHER, AgentId.LEGAL_ANALYST},
    TaskType.CONTRACT_REVIEW: {
        AgentId.CONTRACT_REVIEWER,
        AgentId.LEGAL_RESEARCHER,
        AgentId.COMPLIANCE,
        AgentId.RISK_ANALYST,
    },
    TaskType.OUT_OF_SCOPE: set[AgentId](),
}
_ONLY_FOR_CONTRACTS = {AgentId.CONTRACT_REVIEWER, AgentId.COMPLIANCE, AgentId.RISK_ANALYST}
_AFTER = {
    AgentId.LEGAL_ANALYST: AgentId.LEGAL_RESEARCHER,
    AgentId.COMPLIANCE: AgentId.LEGAL_RESEARCHER,
    AgentId.RISK_ANALYST: AgentId.CONTRACT_REVIEWER,
}


def plan_problems(plan: ExecutionPlan, is_contract: bool) -> list[str]:
    """Rules that go beyond a valid plan: does it have the right specialists for this request?"""
    if is_contract != (plan.task_type is TaskType.CONTRACT_REVIEW):
        return ["the type must be contract_review if a document was uploaded, and only then"]
    agents = [step.agent for step in plan.steps]
    before = plan.steps_before()
    agent_of = {step.step_id: step.agent for step in plan.steps}
    problems = [f"a {plan.task_type} needs the {agent}" for agent in _NEEDED[plan.task_type] - set(agents)]
    problems += [
        f"the {agent} appears {agents.count(agent)} times"
        for agent in _ONLY_FOR_CONTRACTS
        if agents.count(agent) > 1
    ]
    if not is_contract:
        problems += [
            f"without a document there is no work for the {agent}"
            for agent in _ONLY_FOR_CONTRACTS.intersection(agents)
        ]
    for step in plan.steps:
        needed = _AFTER.get(step.agent)
        if needed and needed not in {agent_of[parent] for parent in before[step.step_id]}:
            problems.append(f"step {step.step_id} ({step.agent}) must come after a {needed} step")
    return sorted(problems)


def standard_plan(is_contract: bool) -> ExecutionPlan:
    if not is_contract:
        order: list[tuple[AgentId, str, tuple[str, ...]]] = [
            (AgentId.LEGAL_RESEARCHER, "Find the legal issues and the provisions that bear on them.", ()),
            (AgentId.LEGAL_ANALYST, "Answer the issues from the provisions that were found.", ("s1",)),
            (AgentId.FACT_CHECKER, "Check every claim against the text it cites.", ("s2",)),
            (AgentId.LEGAL_WRITER, "Write the answer.", ("s1", "s2", "s3")),
        ]
    else:
        order = [
            (AgentId.CONTRACT_REVIEWER, "Review every clause on its own terms.", ()),
            (AgentId.LEGAL_RESEARCHER, "Find the provisions that regulate this kind of contract.", ()),
            (
                AgentId.COMPLIANCE,
                "Compare the clauses with the provisions and find what is missing.",
                ("s2",),
            ),
            (AgentId.FACT_CHECKER, "Check every claim against the text it cites.", ("s3",)),
            (AgentId.RISK_ANALYST, "Rate every finding.", ("s1", "s4")),
            (AgentId.LEGAL_WRITER, "Write the report.", ("s1", "s2", "s3", "s4", "s5")),
        ]
    steps = tuple(
        PlanStep(step_id=f"s{number}", agent=agent, objective=objective, depends_on=parents)
        for number, (agent, objective, parents) in enumerate(order, start=1)
    )
    return ExecutionPlan(
        task_type=TaskType.CONTRACT_REVIEW if is_contract else TaskType.LEGAL_QUESTION, steps=steps
    )
