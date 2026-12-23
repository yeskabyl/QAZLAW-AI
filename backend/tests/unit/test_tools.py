"""Every tool call takes the same path, and every failure on it is told to the model and recorded."""

import asyncio
import json
import logging
from collections.abc import Awaitable, Callable
from datetime import timedelta

import pytest
from pydantic import BaseModel

from app.evaluation.memory import MemoryJournal
from app.harness.approvals import VALID_FOR, ApprovalNeeded
from app.harness.contracts import AgentSpec, RetryPolicy, SideEffect, ToolSpec
from app.harness.session import TaskSession
from app.harness.tools import Tool, ToolContext, ToolEngine, ToolFailed, ToolReply
from app.schemas.approval import ApprovalDecision, ApprovalRequest
from app.schemas.base import AgentId, NonEmpty, Schema
from app.schemas.run import Failure
from app.schemas.state import RUNTIME, ApprovalDecided, ApprovalRequested
from tests.fakes import AMPLE, question, running_session
from tests.unit.builders import NOW

SECRET = "MARKER-7f3a"


class Word(Schema):
    word: NonEmpty


def tool(
    run: Callable[[Word, ToolContext], Awaitable[BaseModel]],
    side_effect: SideEffect = SideEffect.READ,
    max_result_chars: int = 1000,
) -> Tool:
    spec = ToolSpec(
        name="echo",
        description="Send the word",
        input_model=Word,
        output_model=Word,
        side_effect=side_effect,
        timeout_s=0.05,
        max_result_chars=max_result_chars,
        retry=RetryPolicy(max_attempts=2, base_delay_s=0.001),
        recipient="a printer" if side_effect is SideEffect.EXTERNAL_ACTION else None,
    )
    return Tool(spec, run)


async def echo(query: Word, _: ToolContext) -> Word:
    return query


def agent(*tools: str) -> AgentSpec:
    return AgentSpec(
        agent_id=AgentId.LEGAL_RESEARCHER,
        role="test",
        model=None,
        tools=frozenset(tools),
        input_model=type(question()),
        output_model=Word,
        budget=AMPLE,
        reads_untrusted=False,
    )


async def call(
    used: Tool,
    arguments: object = None,
    name: str = "echo",
    session: TaskSession | None = None,
    allowed: tuple[str, ...] = ("echo",),
) -> tuple[ToolReply, MemoryJournal]:
    if session is None:
        session, _, _ = await running_session()
    journal: MemoryJournal = session._journal  # type: ignore[assignment]
    async with session.tracer.span("agent_run", "test") as span:
        arguments = {"word": "x"} if arguments is None else arguments
        reply = await ToolEngine([used]).call(agent(*allowed), name, arguments, session, span)
    return reply, journal


async def test_a_listed_tool_runs_and_is_recorded_with_its_content_by_reference() -> None:
    reply, journal = await call(tool(echo))
    span = journal.of_kind("tool_call")[0]
    assert reply == ToolReply('{"word":"x"}')
    assert (span.name, span.failure) == ("echo", None)
    assert (span.input_ref, span.output_ref) != (None, None)
    assert "word" not in span.model_dump_json()


async def test_a_tool_that_exists_is_still_refused_to_an_agent_that_may_not_use_it() -> None:
    reply, journal = await call(tool(echo), allowed=())
    assert reply.failure is Failure.PERMISSION_DENIED
    assert journal.of_kind("tool_call")[0].failure is Failure.PERMISSION_DENIED


async def test_the_name_of_an_unknown_tool_is_not_copied_into_the_trace() -> None:
    reply, journal = await call(tool(echo), name=SECRET)
    assert reply.failure is Failure.PERMISSION_DENIED
    assert journal.of_kind("tool_call")[0].name == "unlisted_tool"


async def test_invalid_input_never_reaches_the_tool() -> None:
    async def forbidden(_: Word, __: ToolContext) -> Word:
        raise AssertionError("the tool ran")

    for arguments in ({}, {"word": ""}, {"word": "x", "extra": 1}, "text"):
        reply, journal = await call(tool(forbidden), arguments)
        assert reply.failure is Failure.INVALID_INPUT
        assert len(journal.of_kind("tool_call")) == 1  # the same input would fail again, so no retry


async def test_a_damaged_result_is_not_passed_on() -> None:
    async def damaged(_: Word, __: ToolContext) -> Word:
        return Word.model_construct(word="")

    reply, journal = await call(tool(damaged))
    assert reply.failure is Failure.INVALID_OUTPUT
    assert [span.attempt for span in journal.of_kind("tool_call")] == [1, 2]


async def test_a_hanging_tool_ends_with_an_error_and_not_with_an_empty_result() -> None:
    async def hang(_: Word, __: ToolContext) -> Word:
        await asyncio.sleep(30)
        raise AssertionError

    reply, journal = await call(tool(hang))
    assert reply.failure is Failure.TIMEOUT
    assert "Do not guess" in reply.text
    assert len(journal.of_kind("tool_call")) == 2


async def test_a_tool_can_explain_an_expected_failure() -> None:
    async def missing(_: Word, __: ToolContext) -> Word:
        raise ToolFailed(Failure.INVALID_INPUT, "Our copy has no such article.")

    reply, _ = await call(tool(missing))
    assert reply.text.startswith("Our copy has no such article.")


async def test_a_defect_in_a_tool_is_logged_without_its_message(caplog: pytest.LogCaptureFixture) -> None:
    async def broken(query: Word, __: ToolContext) -> Word:
        raise RuntimeError(query.word)

    from app.core.logs import JsonFormatter

    with caplog.at_level(logging.ERROR):
        reply, _ = await call(tool(broken), {"word": SECRET})
    lines = [JsonFormatter().format(record) for record in caplog.records]
    assert reply.failure is Failure.UNAVAILABLE
    assert [json.loads(line)["error"] for line in lines] == ["RuntimeError"] * 2
    assert SECRET not in "".join([*lines, reply.text])


async def test_a_long_result_is_cut_visibly() -> None:
    reply, _ = await call(tool(echo, max_result_chars=20), {"word": "long " * 50})
    assert "[Cut: only 20 of" in reply.text


async def _needed(used: Tool, session: TaskSession, word: str) -> ApprovalRequest:
    with pytest.raises(ApprovalNeeded) as stopped:
        await call(used, {"word": word}, session=session)
    return stopped.value.request


async def _decide(session: TaskSession, request: ApprovalRequest, approved: bool) -> None:
    decision = ApprovalDecision(
        approval_id=request.approval_id, approved=approved, decided_by="user", decided_at=NOW
    )
    await session.record(
        (RUNTIME, ApprovalRequested(request=request)), (RUNTIME, ApprovalDecided(decision=decision))
    )


async def test_a_tool_that_leaves_the_platform_waits_for_a_person() -> None:
    session, _, journal = await running_session()
    sender = tool(echo, SideEffect.EXTERNAL_ACTION)

    request = await _needed(sender, session, "x")
    assert request.recipient == "a printer"
    assert journal.of_kind("tool_call")[0].failure is None  # waiting is not a failure
    await _decide(session, request, approved=True)

    reply, _ = await call(sender, session=session)
    assert reply.failure is None
    changed = await _needed(sender, session, "y")  # the approval covers only the exact content
    assert changed.approval_id != request.approval_id


async def test_a_refusal_is_final_for_this_content() -> None:
    session, _, _ = await running_session()
    sender = tool(echo, SideEffect.EXTERNAL_ACTION)
    await _decide(session, await _needed(sender, session, "x"), approved=False)
    reply, _ = await call(sender, session=session)
    assert reply.failure is Failure.PERMISSION_DENIED
    await _needed(sender, session, "y")  # other content is a new question


async def test_an_approval_that_has_run_out_is_asked_for_again() -> None:
    session, _, _ = await running_session()
    sender = tool(echo, SideEffect.EXTERNAL_ACTION)
    first = await _needed(sender, session, "x")
    await _decide(session, first, approved=True)
    session.now = lambda: NOW + VALID_FOR + timedelta(seconds=1)
    assert (await _needed(sender, session, "x")).approval_id != first.approval_id
