"""The loop around the model: every way in which a run can end."""

import json
from collections.abc import Sequence

import pytest

from app.evaluation.memory import MemoryJournal
from app.harness.contracts import AgentSpec, Condition, ModelProfile, RetryPolicy, SideEffect, ToolSpec
from app.harness.limits import LimitReached, Meter
from app.harness.model import ModelCallFailed
from app.harness.runtime import NO_TOOL_CALLS_LEFT, AgentRuntime, RunReport
from app.harness.session import TaskSession
from app.harness.tools import Tool, ToolContext, ToolEngine
from app.schemas.base import AgentId, NonEmpty, Schema
from app.schemas.run import Budget, Failure, Outcome, Usage
from tests.fakes import AMPLE, ScriptedModel, message, question, running_session, says, uses


class Answer(Schema):
    text: NonEmpty


class Word(Schema):
    word: NonEmpty


async def _echo(query: Word, _: ToolContext) -> Word:
    return query


ECHO = Tool(
    ToolSpec(
        name="echo",
        description="Return the word",
        input_model=Word,
        output_model=Word,
        side_effect=SideEffect.READ,
        timeout_s=5,
        max_result_chars=100,
    ),
    _echo,
)
GOOD = says(Answer(text="done"))
CALL = uses(("echo", {"word": "x"}))
SKILLS = frozenset({Condition.LEGAL_QUESTION})


def agent(budget: Budget = AMPLE, max_output_tokens: int = 1000, timeout_s: float = 60) -> AgentSpec:
    return AgentSpec(
        agent_id=AgentId.LEGAL_ANALYST,
        role="You answer.",
        model=ModelProfile(model="m", effort="low", max_output_tokens=max_output_tokens, timeout_s=timeout_s),
        tools=frozenset({"echo"}),
        input_model=type(question()),
        output_model=Answer,
        budget=budget,
        retry=RetryPolicy(max_attempts=3, base_delay_s=0.001),
        reads_untrusted=True,
    )


def limited(**limits: float) -> AgentSpec:
    return agent(AMPLE.model_copy(update=limits))


async def run(
    model: ScriptedModel, spec: AgentSpec | None = None, session: TaskSession | None = None
) -> tuple[RunReport[Answer], MemoryJournal]:
    if session is None:
        session, _, journal = await running_session()
    else:
        journal = session._journal  # type: ignore[assignment]

    def check(answer: Answer) -> Sequence[str]:
        return ["text: must not be 'wrong'"] if answer.text == "wrong" else []

    runtime = AgentRuntime(model, ToolEngine([ECHO]), {})
    report = await runtime.run(spec or agent(), question(), Answer, session, SKILLS, check)
    return report, journal


async def test_a_run_returns_a_typed_result_and_leaves_a_trace() -> None:
    model = ScriptedModel(CALL, GOOD)
    report, journal = await run(model)

    assert (report.outcome, report.failure, report.output) == (Outcome.COMPLETED, None, Answer(text="done"))
    assert (report.usage.turns, report.usage.tool_calls) == (2, 1)
    assert (report.usage.input_tokens, report.usage.output_tokens) == (200, 100)

    whole, tool, calls = (
        journal.of_kind("agent_run"),
        journal.of_kind("tool_call"),
        journal.of_kind("model_call"),
    )
    assert (len(whole), len(tool), len(calls)) == (1, 1, 2)
    assert {span.parent_id for span in (*tool, *calls)} == {whole[0].span_id}
    assert whole[0].output_ref is not None
    assert journal.contents[whole[0].output_ref] == '{"text":"done"}'


async def test_the_input_is_data_and_never_part_of_the_instructions() -> None:
    model = ScriptedModel(GOOD)
    await run(model)
    request = model.requests[0]
    assert question().text not in request.system
    assert json.loads(str(request.messages[0]["content"]))["text"] == question().text


async def test_the_result_of_a_tool_goes_back_to_the_model() -> None:
    model = ScriptedModel(CALL, GOOD)
    await run(model)
    assert json.dumps(model.requests[1].messages[-1]).count('\\"word\\":\\"x\\"') == 1


@pytest.mark.parametrize(
    ("limits", "calls"),
    [
        ({"max_turns": 3}, 3),
        ({"max_output_tokens": 1060}, 2),  # each call may use 1000 and really uses 50
        ({"max_input_tokens": 1500}, 2),
    ],
)
async def test_a_model_that_never_finishes_is_stopped(limits: dict[str, float], calls: int) -> None:
    model = ScriptedModel(uses(("echo", {"word": "x"}), input_tokens=700), repeat=True)
    report, journal = await run(model, limited(**limits))
    assert (report.outcome, report.failure, report.output) == (
        Outcome.CAPPED,
        Failure.BUDGET_EXHAUSTED,
        None,
    )
    assert len(model.requests) == calls
    assert journal.of_kind("agent_run")[0].failure is Failure.BUDGET_EXHAUSTED


async def test_a_call_that_could_pass_a_limit_is_not_made() -> None:
    model = ScriptedModel(GOOD)
    report, _ = await run(model, limited(max_output_tokens=999))
    assert (report.outcome, len(model.requests)) == (Outcome.CAPPED, 0)


async def test_without_tool_calls_the_model_may_still_finish_but_the_run_is_incomplete() -> None:
    model = ScriptedModel(uses(("echo", {"word": "x"}), ("echo", {"word": "y"})), GOOD)
    report, _ = await run(model, limited(max_tool_calls=1))
    assert (report.outcome, report.failure) == (Outcome.CAPPED, Failure.BUDGET_EXHAUSTED)
    assert report.output == Answer(text="done")
    assert NO_TOOL_CALLS_LEFT in json.dumps(model.requests[1].messages[-1])


async def test_an_agent_without_tools_is_refused_one_and_the_attempt_is_recorded() -> None:
    """It can be the first sign of a command in a document. No limit was reached, so the run is complete."""
    model = ScriptedModel(uses(("send_email", {"to": "x"})), GOOD)
    alone = agent().model_copy(update={"tools": frozenset(), "budget": limited(max_tool_calls=0).budget})
    report, journal = await run(model, alone)
    assert (report.outcome, report.output) == (Outcome.COMPLETED, Answer(text="done"))
    [attempt] = journal.of_kind("tool_call")
    assert (attempt.name, attempt.failure) == ("unlisted_tool", Failure.PERMISSION_DENIED)


async def test_a_model_that_hangs_is_stopped_by_the_clock() -> None:
    model = ScriptedModel(GOOD, delay_s=30)
    report, journal = await run(model, limited(max_seconds=0.05))
    assert (report.outcome, report.failure) == (Outcome.CAPPED, Failure.TIMEOUT)
    assert journal.of_kind("model_call")[0].failure is Failure.CANCELLED


async def test_one_slow_call_is_repeated_and_counted() -> None:
    model = ScriptedModel(GOOD, repeat=True, delay_s=30)
    report, journal = await run(model, agent(timeout_s=0.02))
    assert (report.outcome, report.failure) == (Outcome.FAILED, Failure.TIMEOUT)
    assert [span.failure for span in journal.of_kind("model_call")] == [Failure.TIMEOUT] * 3
    assert report.usage.input_tokens > 0  # the provider may charge for what it received


async def test_a_busy_service_is_asked_again_and_then_given_up() -> None:
    busy = ModelCallFailed(Failure.RATE_LIMITED, retry_after_s=0.001)
    report, journal = await run(ScriptedModel(busy, busy, GOOD))
    assert report.outcome is Outcome.COMPLETED
    assert [span.attempt for span in journal.of_kind("model_call")] == [1, 2, 3]

    report, _ = await run(ScriptedModel(busy, busy, busy))
    assert (report.outcome, report.failure) == (Outcome.FAILED, Failure.RATE_LIMITED)


async def test_a_wait_longer_than_the_time_left_is_not_started() -> None:
    busy = ModelCallFailed(Failure.RATE_LIMITED, retry_after_s=3600)
    report, _ = await run(ScriptedModel(busy, GOOD))
    assert (report.outcome, report.failure) == (Outcome.CAPPED, Failure.BUDGET_EXHAUSTED)


@pytest.mark.parametrize(
    ("reply", "outcome", "failure"),
    [
        (says("I cannot help", stop="refusal"), Outcome.FAILED, Failure.REFUSED),
        (uses(("echo", {"word": "x"}), stop="max_tokens"), Outcome.CAPPED, Failure.BUDGET_EXHAUSTED),
        (uses(("echo", {"word": "x"}), stop="refusal"), Outcome.FAILED, Failure.REFUSED),
        (says("", stop="model_context_window_exceeded"), Outcome.CAPPED, Failure.BUDGET_EXHAUSTED),
        (says("", stop="compaction"), Outcome.FAILED, Failure.UNAVAILABLE),
        (ModelCallFailed(Failure.PERMISSION_DENIED), Outcome.FAILED, Failure.PERMISSION_DENIED),
        (ModelCallFailed(Failure.INVALID_INPUT), Outcome.FAILED, Failure.INVALID_INPUT),
    ],
    ids=[
        "refusal",
        "cut-tool-call",
        "refused-tool-call",
        "context",
        "unexpected",
        "no-access",
        "bad-request",
    ],
)
async def test_other_stops_end_the_run_at_once_and_run_no_tool(
    reply: object, outcome: Outcome, failure: Failure
) -> None:
    model = ScriptedModel(reply)  # type: ignore[arg-type]
    report, journal = await run(model)
    assert (report.outcome, report.failure, report.output) == (outcome, failure, None)
    assert (len(model.requests), len(journal.of_kind("tool_call"))) == (1, 0)


@pytest.mark.parametrize(
    "bad", [says('{"text": ""}'), says("no json"), says(Answer(text="wrong")), message([], "end_turn")]
)
async def test_an_invalid_result_goes_back_with_the_reason(bad: object) -> None:
    model = ScriptedModel(bad, GOOD)  # type: ignore[arg-type]
    report, _ = await run(model)
    assert report.output == Answer(text="done")
    assert "was not accepted" in str(model.requests[1].messages[-1]["content"])


async def test_a_result_that_stays_invalid_fails_the_run() -> None:
    model = ScriptedModel(says(Answer(text="wrong")), repeat=True)
    report, _ = await run(model)
    assert (report.outcome, report.failure, report.output) == (Outcome.FAILED, Failure.INVALID_OUTPUT, None)
    assert len(model.requests) == 3


async def test_a_reply_that_broke_the_schema_is_thrown_away_and_asked_for_again() -> None:
    broken = uses(("echo", {"word": "x"}), stop="schema_enforcement_failed")
    model = ScriptedModel(broken, GOOD)
    report, journal = await run(model)
    assert report.outcome is Outcome.COMPLETED
    assert model.requests[1].messages == model.requests[0].messages
    assert journal.of_kind("tool_call") == []


async def test_runs_of_one_task_share_its_budget() -> None:
    session, _, _ = await running_session(AMPLE.model_copy(update={"max_turns": 3}))
    first, _ = await run(ScriptedModel(CALL, GOOD), session=session)
    second, _ = await run(ScriptedModel(CALL, GOOD), session=session)
    assert (first.outcome, second.outcome) == (Outcome.COMPLETED, Outcome.CAPPED)


async def test_two_calls_at_once_cannot_overspend_together() -> None:
    task = Meter(AMPLE.model_copy(update={"max_output_tokens": 1500}))
    worst = Usage(turns=1, output_tokens=1000)
    with Meter(AMPLE, parent=task).reserve(worst) as first:
        with pytest.raises(LimitReached, match="output_tokens"):
            Meter(AMPLE, parent=task).reserve(worst)
        first.settle(Usage(turns=1, output_tokens=200))
    with Meter(AMPLE, parent=task).reserve(worst):
        pass
    assert task.usage.output_tokens == 200
