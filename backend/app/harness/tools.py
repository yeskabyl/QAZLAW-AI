"""The only way for an agent to use a tool.

Every call takes the same path: is the tool on this agent's list, is the input valid, does a person have to
agree, then the time limit, the retries, the check of the result and the record. A tool that fails returns
an error to the model. It never returns an empty result that looks like "nothing found".
"""

import asyncio
import json
import logging
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass
from typing import Any

from anthropic import transform_schema
from anthropic.types.beta import BetaToolParam
from pydantic import BaseModel, ValidationError

from app.harness.approvals import ApprovalNeeded, is_approved
from app.harness.contracts import AgentSpec, SideEffect, ToolSpec
from app.harness.session import TaskSession
from app.harness.trace import OpenSpan
from app.schemas.approval import ApprovalKind
from app.schemas.base import AgentId
from app.schemas.run import Failure

log = logging.getLogger(__name__)

_APPROVAL = {
    SideEffect.EXTERNAL_DISCLOSURE: ApprovalKind.SEND_DOCUMENT,
    SideEffect.EXTERNAL_ACTION: ApprovalKind.EXTERNAL_ACTION,
}
_ADVICE = "Do not guess what the tool would have returned."


@dataclass(frozen=True)
class ToolContext:
    """What a tool may know about the call: the task, and the agent on whose behalf it runs."""

    session: TaskSession
    agent: AgentId
    span: OpenSpan  # what the tool does in turn is recorded under this call


class ToolFailed(Exception):
    """An expected failure. The message is shown to the model, so it must help it to go on."""

    def __init__(self, failure: Failure, message: str) -> None:
        super().__init__(message)
        self.failure = failure
        self.message = message


@dataclass(frozen=True)
class Tool:
    spec: ToolSpec
    run: Callable[[Any, ToolContext], Awaitable[BaseModel]]


@dataclass(frozen=True)
class ToolReply:
    text: str
    failure: Failure | None = None


def describe(error: ValidationError, most: int = 10) -> list[str]:
    """What is wrong with a value, in words a model can act on."""
    return [
        f"{'.'.join(map(str, item['loc'])) or 'value'}: {item['msg']}"
        for item in error.errors(include_url=False, include_context=False)[:most]
    ]


class ToolEngine:
    def __init__(
        self, tools: Iterable[Tool], sleep: Callable[[float], Awaitable[None]] = asyncio.sleep
    ) -> None:
        self._tools = {tool.spec.name: tool for tool in tools}
        self._sleep = sleep

    @property
    def specs(self) -> list[ToolSpec]:
        return [tool.spec for tool in self._tools.values()]

    def definitions(self, agent: AgentSpec) -> list[BetaToolParam]:
        """The tools this agent is told about, always in the same order so that the prompt can be cached."""
        return [
            {
                "name": name,
                "description": self._tools[name].spec.description,
                "input_schema": transform_schema(self._tools[name].spec.input_model),
                "strict": True,
            }
            for name in sorted(agent.tools)
        ]

    async def call(
        self, agent: AgentSpec, name: str, arguments: object, session: TaskSession, parent: OpenSpan
    ) -> ToolReply:
        tool = self._tools.get(name) if name in agent.tools else None
        # The model chose this name, so an unknown one is not copied into the trace.
        label = tool.spec.name if tool else "unlisted_tool"
        attempt = 0
        while True:
            attempt += 1
            async with session.tracer.span(
                "tool_call", label, agent=agent.agent_id, parent=parent, attempt=attempt
            ) as span:
                span.input_ref = await session.tracer.keep(
                    json.dumps({"tool": name, "arguments": arguments}, ensure_ascii=False, default=str)
                )
                reply = await self._try(tool, arguments, ToolContext(session, agent.agent_id, span))
                span.failure = reply.failure
                span.output_ref = await session.tracer.keep(reply.text)
            if tool is None or reply.failure is None or not tool.spec.retry.allows(reply.failure, attempt):
                return reply
            await self._sleep(tool.spec.retry.delay_s(attempt))

    async def _try(self, tool: Tool | None, arguments: object, context: ToolContext) -> ToolReply:
        if tool is None:
            return ToolReply("You may not use this tool.", Failure.PERMISSION_DENIED)
        spec = tool.spec
        try:
            payload = spec.input_model.model_validate(arguments)
        except ValidationError as error:
            problems = "\n".join(describe(error))
            return ToolReply(f"The input is not valid:\n{problems}", Failure.INVALID_INPUT)
        if spec.needs_approval and not is_approved(
            context.session,
            _APPROVAL[spec.side_effect],
            f"{spec.name}\n{payload.model_dump_json()}",
            summary=spec.description,
            recipient=spec.recipient,
        ):
            return ToolReply("The user refused this action.", Failure.PERMISSION_DENIED)
        try:
            async with asyncio.timeout(spec.timeout_s) as limit:
                result = await tool.run(payload, context)
            checked = spec.output_model.model_validate(result.model_dump())
        except ToolFailed as error:
            return ToolReply(f"{error.message} {_ADVICE}", error.failure)
        except ApprovalNeeded:
            raise
        except TimeoutError:
            failure = Failure.TIMEOUT if limit.expired() else Failure.UNAVAILABLE
            return ToolReply(f"The tool did not answer in time. {_ADVICE}", failure)
        except ValidationError:
            return ToolReply(f"The tool returned a damaged result. {_ADVICE}", Failure.INVALID_OUTPUT)
        except Exception:
            # A defect in a tool must not end the whole run, but it must be visible to us.
            log.exception("tool_failed", extra={"tool": spec.name, "task_id": context.session.state.task_id})
            return ToolReply(f"The tool failed. {_ADVICE}", Failure.UNAVAILABLE)
        text = checked.model_dump_json()
        if len(text) > (most := spec.max_result_chars):
            text = f"{text[:most]}\n[Cut: only {most} of {len(text)} characters are shown]"
        return ToolReply(text)
