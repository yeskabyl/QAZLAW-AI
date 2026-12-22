"""Limits, retries, permissions and message routes, as declared for the Phase 2 runtime."""

import pytest
from pydantic import ValidationError

from app.harness.contracts import (
    AgentMessage,
    AgentSpec,
    Assignment,
    Body,
    Condition,
    ModelProfile,
    RetrievalQuery,
    RetryPolicy,
    ReworkRequest,
    RunResult,
    SideEffect,
    SkillManifest,
    ToolSpec,
    wiring_errors,
)
from app.schemas.base import MAX_REWORK_CYCLES, AgentId, Language
from app.schemas.claims import Claim
from app.schemas.legal import Evidence
from app.schemas.run import Budget, Failure, Outcome, Usage
from app.schemas.state import TaskRequest
from tests.unit.builders import NOW, TODAY

BUDGET = Budget(max_turns=4, max_tool_calls=0, max_input_tokens=1000, max_output_tokens=100, max_seconds=60)
SEARCH = ToolSpec(
    name="search_law",
    description="Search the legislation",
    input_model=RetrievalQuery,
    output_model=Evidence,
    side_effect=SideEffect.READ,
    timeout_s=10,
    max_result_chars=20_000,
)
SEND = SEARCH.model_copy(
    update={"name": "send_email", "side_effect": SideEffect.EXTERNAL_ACTION, "recipient": "a mail server"}
)
SAVE = SEARCH.model_copy(update={"name": "save_note", "side_effect": SideEffect.INTERNAL_WRITE})
RESEARCH = SkillManifest(
    name="legal-research",
    description="Find the provisions that bear on a question",
    activate_when=frozenset({Condition.LEGAL_QUESTION}),
    inputs=("text", "as_of"),
    output_format="A list of legal issues",
    tools=frozenset({"search_law"}),
    on_error=("If nothing relevant is found, report that as an open point",),
    instructions="Search before answering.",
)


def agent(agent_id: AgentId, **changes: object) -> AgentSpec:
    spec = AgentSpec(
        agent_id=agent_id,
        role="test",
        model=ModelProfile(model="claude-opus-5-6", effort="medium", max_output_tokens=8000),
        input_model=TaskRequest,
        output_model=Claim,
        budget=BUDGET,
        reads_untrusted=True,
    )
    return spec.model_copy(update=changes)


def test_limits_are_passed_only_when_exceeded() -> None:
    planned = Usage(turns=3, input_tokens=900, output_tokens=50).plus(Usage(turns=1, input_tokens=100))
    assert planned.over(BUDGET) == ()
    assert planned.plus(Usage(turns=1, tool_calls=1)).over(BUDGET) == ("turns", "tool_calls")


def test_input_from_the_cache_counts_by_its_price() -> None:
    repeated = Usage(input_tokens=5000, cached_input_tokens=4200)
    assert repeated.charged_input_tokens == 800 + 210
    assert repeated.over(BUDGET) == ("input_tokens",)
    assert Usage(input_tokens=5000, cached_input_tokens=4400).over(BUDGET) == ()


def test_only_passing_failures_are_retried_and_not_forever() -> None:
    policy = RetryPolicy(max_attempts=3)
    retried = {failure for failure in Failure if policy.allows(failure, attempts_made=1)}
    assert retried == {
        Failure.TIMEOUT,
        Failure.RATE_LIMITED,
        Failure.UNAVAILABLE,
        Failure.INVALID_OUTPUT,
    }
    assert not policy.allows(Failure.TIMEOUT, attempts_made=3)


def test_a_complete_configuration_has_no_wiring_errors() -> None:
    agents = [agent(agent_id) for agent_id in AgentId if agent_id is not AgentId.LEGAL_RESEARCHER]
    researcher = agent(
        AgentId.LEGAL_RESEARCHER,
        tools=frozenset({"search_law"}),
        skills=frozenset({"legal-research"}),
    )
    assert wiring_errors([*agents, researcher], [SEARCH, SEND], [RESEARCH]) == []


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"tools": frozenset({"no_such_tool"})}, "unknown tool"),
        ({"skills": frozenset({"no-such-skill"})}, "unknown skill"),
        ({"skills": frozenset({"legal-research"})}, "needs tools the agent may not use"),
        (
            {
                "skills": frozenset({"legal-research"}),
                "tools": frozenset({"search_law"}),
                "input_model": Usage,
            },
            "needs input the agent does not get: ['as_of', 'text']",
        ),
        ({"tools": frozenset({"send_email"})}, "only reading tools"),
        ({"tools": frozenset({"save_note"})}, "only reading tools"),
    ],
)
def test_wiring_mistakes_are_found_at_startup(changes: dict[str, object], message: str) -> None:
    agents = [agent(agent_id) for agent_id in AgentId if agent_id is not AgentId.LEGAL_ANALYST]
    analyst = agent(AgentId.LEGAL_ANALYST, **changes)
    errors = wiring_errors([*agents, analyst], [SEARCH, SEND, SAVE], [RESEARCH])
    assert len(errors) == 1
    assert message in errors[0]


def test_a_missing_agent_is_a_wiring_error() -> None:
    assert len(wiring_errors([], [], [])) == len(AgentId)


def message(sender: AgentId, recipient: AgentId, body: Body, in_reply_to: str | None = None) -> AgentMessage:
    return AgentMessage(
        message_id="m1",
        task_id="t1",
        sender=sender,
        recipient=recipient,
        sent_at=NOW,
        in_reply_to=in_reply_to,
        body=body,
    )


WORK = Assignment(step_id="s1", objective="test")
QUERY = RetrievalQuery(text="review period", as_of=TODAY, languages=(Language.RU, Language.KZ))
REWORK = ReworkRequest(reasons={"c1": "The quote is not in the article"}, cycle=1)
DONE = RunResult(outcome=Outcome.COMPLETED, usage=Usage())


def test_the_routes_the_workflow_needs_are_open() -> None:
    message(AgentId.ORCHESTRATOR, AgentId.LEGAL_ANALYST, WORK)
    message(AgentId.LEGAL_RESEARCHER, AgentId.RETRIEVAL, QUERY)
    message(AgentId.FACT_CHECKER, AgentId.COMPLIANCE, REWORK)
    message(AgentId.LEGAL_ANALYST, AgentId.ORCHESTRATOR, DONE, in_reply_to="m0")


@pytest.mark.parametrize(
    ("sender", "recipient", "body"),
    [
        (AgentId.LEGAL_ANALYST, AgentId.LEGAL_RESEARCHER, WORK),
        (AgentId.LEGAL_WRITER, AgentId.RETRIEVAL, QUERY),
        (AgentId.LEGAL_ANALYST, AgentId.FACT_CHECKER, REWORK),
        (AgentId.FACT_CHECKER, AgentId.LEGAL_WRITER, REWORK),
        (AgentId.LEGAL_ANALYST, AgentId.FACT_CHECKER, DONE),
    ],
)
def test_agents_cannot_open_other_conversations(sender: AgentId, recipient: AgentId, body: Body) -> None:
    with pytest.raises(ValidationError, match="may not send"):
        message(sender, recipient, body)


def test_an_unfinished_run_says_why() -> None:
    assert RunResult(outcome=Outcome.CAPPED, failure=Failure.BUDGET_EXHAUSTED, usage=Usage()).failure
    with pytest.raises(ValidationError):
        RunResult(outcome=Outcome.FAILED, usage=Usage())
    with pytest.raises(ValidationError):
        RunResult(outcome=Outcome.COMPLETED, failure=Failure.TIMEOUT, usage=Usage())


def test_only_tools_that_leave_the_platform_need_approval() -> None:
    assert [tool.needs_approval for tool in (SEARCH, SAVE, SEND)] == [False, False, True]


def test_rework_is_bounded() -> None:
    with pytest.raises(ValidationError):
        ReworkRequest(reasons={"c1": "Still wrong"}, cycle=MAX_REWORK_CYCLES + 1)


def test_a_tool_that_sends_something_must_name_the_recipient() -> None:
    with pytest.raises(ValidationError, match="who receives it"):
        ToolSpec.model_validate(SEND.model_dump() | {"recipient": None})


def test_a_skill_applies_only_under_its_conditions() -> None:
    always = RESEARCH.model_copy(update={"activate_when": frozenset({Condition.ALWAYS})})
    contract = frozenset({Condition.CONTRACT_REVIEW})
    assert always.applies(contract)
    assert not RESEARCH.applies(contract)
    assert RESEARCH.applies(contract | {Condition.LEGAL_QUESTION})
