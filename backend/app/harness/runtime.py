"""The loop that runs every agent that uses a model.

Call the model, look at why it stopped, run the tools it asked for, and repeat until there is a valid
result or a limit is reached. Each way to stop has a defined outcome, and none of them is silent.
"""

import asyncio
import json
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass

from anthropic import transform_schema
from anthropic.types.beta import (
    BetaMessage,
    BetaMessageParam,
    BetaToolParam,
    BetaToolResultBlockParam,
    BetaToolUseBlock,
)
from pydantic import BaseModel, ValidationError

from app.harness.contracts import AgentSpec, Condition, ModelProfile, SkillManifest
from app.harness.limits import LimitReached, Meter
from app.harness.model import ModelCallFailed, ModelClient, ModelRequest, estimate_tokens, usage_of
from app.harness.prompt import system_prompt, user_message
from app.harness.session import TaskSession
from app.harness.tools import ToolEngine, describe
from app.harness.trace import OpenSpan
from app.schemas.run import Failure, Outcome, Usage

NO_TOOL_CALLS_LEFT = "No tool calls are left. Give your final result with what you have, and name the gaps."


@dataclass(frozen=True)
class RunReport[Out: BaseModel]:
    """How a run ended. ``output`` can be present although the run was capped; then it is incomplete."""

    outcome: Outcome
    usage: Usage
    failure: Failure | None = None
    output: Out | None = None


class _RunFailed(Exception):
    def __init__(self, failure: Failure) -> None:
        super().__init__(failure.value)
        self.failure = failure


def _accept_everything(_: BaseModel) -> Sequence[str]:
    return ()


@dataclass
class _Conversation:
    """The messages of one run. Only ever appended to: the API rejects a history that was edited."""

    profile: ModelProfile
    system: str
    tools: list[BetaToolParam]
    output_schema: dict[str, object]
    messages: list[BetaMessageParam]
    counted_tokens: int = 0  # what the API said about the messages before ``counted``
    counted: int = 0

    def request(self) -> ModelRequest:
        return ModelRequest(self.profile, self.system, tuple(self.messages), self.tools, self.output_schema)

    def expected_input(self) -> int:
        new = self.messages[self.counted :]
        if self.counted == 0:
            new_text = json.dumps([self.system, self.tools, self.output_schema, new], ensure_ascii=False)
        else:
            new_text = json.dumps(new, ensure_ascii=False)
        return self.counted_tokens + estimate_tokens(new_text)

    def add_reply(self, reply: BetaMessage) -> None:
        self.messages.append({"role": "assistant", "content": reply.content})
        usage = usage_of(reply)
        self.counted_tokens = usage.input_tokens + usage.output_tokens
        self.counted = len(self.messages)


class AgentRuntime:
    def __init__(
        self,
        model: ModelClient,
        tools: ToolEngine,
        skills: Mapping[str, SkillManifest],
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self._model = model
        self._tools = tools
        self._skills = skills
        self._sleep = sleep

    async def run[Out: BaseModel](
        self,
        agent: AgentSpec,
        payload: BaseModel,
        output: type[Out],
        session: TaskSession,
        conditions: frozenset[Condition],
        check: Callable[[Out], Sequence[str]] = _accept_everything,
    ) -> RunReport[Out]:
        """Run one agent on one input.

        ``check`` looks for mistakes that a schema cannot express, such as a claim that depends on an
        unknown claim. Its answers go back to the model, which may then correct the result.
        """
        if agent.model is None or output is not agent.output_model:
            raise TypeError(f"{agent.agent_id} does not produce {output.__name__} with a model")
        meter = Meter(agent.budget, parent=session.meter)
        skills = [self._skills[name] for name in sorted(agent.skills)]
        conversation = _Conversation(
            profile=agent.model,
            system=system_prompt(agent, skills, conditions),
            tools=self._tools.definitions(agent),
            output_schema=transform_schema(output),
            messages=[{"role": "user", "content": user_message(payload)}],
        )
        async with session.tracer.span("agent_run", agent.agent_id.value, agent=agent.agent_id) as span:
            span.input_ref = await session.tracer.keep(
                json.dumps([conversation.system, user_message(payload)], ensure_ascii=False)
            )
            result, failure, outcome = None, None, Outcome.COMPLETED
            try:
                async with asyncio.timeout(meter.seconds_left) as limit:
                    result, complete = await self._converse(
                        agent, conversation, output, session, meter, span, check
                    )
                if not complete:
                    failure, outcome = Failure.BUDGET_EXHAUSTED, Outcome.CAPPED
            except LimitReached:
                failure, outcome = Failure.BUDGET_EXHAUSTED, Outcome.CAPPED
            except TimeoutError:
                if not limit.expired():
                    raise
                failure, outcome = Failure.TIMEOUT, Outcome.CAPPED
            except _RunFailed as error:
                failure, outcome = error.failure, Outcome.FAILED
            span.failure, span.usage = failure, meter.usage
            if result is not None:
                span.output_ref = await session.tracer.keep(result.model_dump_json())
        return RunReport(outcome, meter.usage, failure, result)

    async def _converse[Out: BaseModel](
        self,
        agent: AgentSpec,
        conversation: _Conversation,
        output: type[Out],
        session: TaskSession,
        meter: Meter,
        span: OpenSpan,
        check: Callable[[Out], Sequence[str]],
    ) -> tuple[Out, bool]:
        """Return the result, and whether the run had all the tool calls it asked for."""
        rejected, complete = 0, True
        while True:
            reply = await self._ask(agent, conversation, session, meter, span)
            problems: Sequence[str] = ()
            match reply.stop_reason:
                case "tool_use":
                    conversation.add_reply(reply)
                    calls = [block for block in reply.content if isinstance(block, BetaToolUseBlock)]
                    answers = []
                    for call in calls:
                        answer, within_limit = await self._use_tool(agent, call, session, meter, span)
                        answers.append(answer)
                        complete = complete and within_limit
                    conversation.messages.append({"role": "user", "content": answers})
                    continue
                case "pause_turn":
                    conversation.add_reply(reply)
                    continue
                case "end_turn" | "stop_sequence":
                    result, problems = _read(reply, output, check)
                    if result is not None:
                        return result, complete
                    conversation.add_reply(reply)
                case "schema_enforcement_failed":
                    pass  # the documentation says to discard this reply and to send the request again
                case "max_tokens":
                    raise LimitReached("output_tokens")
                case "model_context_window_exceeded":
                    raise LimitReached("input_tokens")
                case "refusal":
                    raise _RunFailed(Failure.REFUSED)
                case _:
                    raise _RunFailed(Failure.UNAVAILABLE)
            rejected += 1
            if not agent.retry.allows(Failure.INVALID_OUTPUT, rejected):
                raise _RunFailed(Failure.INVALID_OUTPUT)
            if problems:
                text = "Your result was not accepted:\n" + "\n".join(f"- {item}" for item in problems)
                conversation.messages.append(
                    {"role": "user", "content": f"{text}\nCorrect this and send the complete result again."}
                )

    async def _ask(
        self,
        agent: AgentSpec,
        conversation: _Conversation,
        session: TaskSession,
        meter: Meter,
        parent: OpenSpan,
    ) -> BetaMessage:
        """One reply from the model. Repeats the call when the service, not the request, was the problem."""
        profile, attempt = conversation.profile, 0
        while True:
            attempt += 1
            worst = Usage(
                turns=1, input_tokens=conversation.expected_input(), output_tokens=profile.max_output_tokens
            )
            failed: ModelCallFailed | None = None
            with meter.reserve(worst) as call:
                async with session.tracer.span(
                    "model_call", profile.model, agent=agent.agent_id, parent=parent, attempt=attempt
                ) as span:
                    try:
                        async with asyncio.timeout(profile.timeout_s) as limit:
                            reply = await self._model.send(conversation.request())
                        if reply.stop_reason == "server_timeout":
                            failed = ModelCallFailed(Failure.TIMEOUT)
                    except ModelCallFailed as error:
                        failed = error
                    except TimeoutError:
                        if not limit.expired():
                            raise
                        failed = ModelCallFailed(Failure.TIMEOUT)
                    if failed is None:
                        span.usage = usage_of(reply)
                        span.output_ref = await session.tracer.keep(_as_json(reply))
                    else:
                        span.failure = failed.failure
                        if failed.failure is Failure.TIMEOUT:
                            # We do not know what the provider will charge, so count what was sent.
                            span.usage = Usage(input_tokens=worst.input_tokens)
                    call.settle(span.usage)
            if failed is None:
                return reply
            if not agent.retry.allows(failed.failure, attempt):
                raise _RunFailed(failed.failure)
            delay = max(agent.retry.delay_s(attempt), failed.retry_after_s or 0.0)
            if delay >= meter.seconds_left:
                raise LimitReached("seconds")
            await self._sleep(delay)

    async def _use_tool(
        self, agent: AgentSpec, call: BetaToolUseBlock, session: TaskSession, meter: Meter, span: OpenSpan
    ) -> tuple[BetaToolResultBlockParam, bool]:
        if not agent.tools:
            # No limit was reached: this agent never had a tool. The attempt belongs into the trace, because
            # it can be the first sign of a command in a document.
            refusal = await self._tools.call(agent, call.name, call.input, session, span)
            return _tool_result(call, refusal.text, failed=True), True
        text, failed, within_limit = NO_TOOL_CALLS_LEFT, True, True
        try:
            with meter.reserve(Usage(tool_calls=1)) as reservation:
                reservation.settle(Usage(tool_calls=1))
                reply = await self._tools.call(agent, call.name, call.input, session, span)
                text, failed = reply.text, reply.failure is not None
        except LimitReached as error:
            if error.limits != ("tool_calls",):
                raise
            within_limit = False
        return _tool_result(call, text, failed), within_limit


def _tool_result(call: BetaToolUseBlock, text: str, failed: bool) -> BetaToolResultBlockParam:
    return {"type": "tool_result", "tool_use_id": call.id, "content": text, "is_error": failed}


def _read[Out: BaseModel](
    reply: BetaMessage, output: type[Out], check: Callable[[Out], Sequence[str]]
) -> tuple[Out | None, Sequence[str]]:
    """The result from the last text block, or what is wrong with it."""
    texts = [block.text for block in reply.content if block.type == "text"]
    if not texts:
        return None, ("The reply contains no result.",)
    try:
        result = output.model_validate_json(texts[-1])
    except ValidationError as error:
        return None, describe(error)
    problems = check(result)
    return (None, problems) if problems else (result, ())


def _as_json(reply: BetaMessage) -> str:
    return reply.model_dump_json(include={"content", "stop_reason", "model"}, exclude_none=True)
