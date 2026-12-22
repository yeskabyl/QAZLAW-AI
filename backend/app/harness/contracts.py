"""What the harness must know about agents, tools and skills, and the messages agents exchange.

These are declarations. ``runtime.py`` and ``tools.py`` enforce them.
"""

import random
from collections.abc import Iterable, Mapping
from datetime import date
from enum import StrEnum
from typing import Annotated, Literal, Self

from pydantic import (
    AwareDatetime,
    BaseModel,
    Field,
    PositiveFloat,
    PositiveInt,
    StringConstraints,
    model_validator,
)

from app.schemas.base import MAX_REWORK_CYCLES, ActId, AgentId, ArticleNumber, Language, NonEmpty, Schema
from app.schemas.run import Budget, Failure, Outcome, Usage

ToolName = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{0,63}$")]
SkillName = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9-]{0,63}$")]
SpanKind = Literal["agent_run", "model_call", "tool_call", "approval_wait"]


# --- Retries -----------------------------------------------------------------------------------------

_WORTH_RETRYING = {Failure.TIMEOUT, Failure.RATE_LIMITED, Failure.UNAVAILABLE, Failure.INVALID_OUTPUT}


class RetryPolicy(Schema):
    max_attempts: Annotated[int, Field(ge=1, le=5)] = 3
    base_delay_s: PositiveFloat = 1.0

    def allows(self, failure: Failure, attempts_made: int) -> bool:
        """A refusal, a denied permission or an empty budget gives the same answer every time."""
        return failure in _WORTH_RETRYING and attempts_made < self.max_attempts

    def delay_s(self, attempts_made: int) -> float:
        """Twice as long each time, and random, so that parallel steps do not retry in step."""
        return self.base_delay_s * 2.0 ** (attempts_made - 1) * random.uniform(0.5, 1.0)


# --- Tools, skills and agents ------------------------------------------------------------------------


class SideEffect(StrEnum):
    READ = "read"
    INTERNAL_WRITE = "internal_write"
    EXTERNAL_DISCLOSURE = "external_disclosure"  # sends user data to a third party
    EXTERNAL_ACTION = "external_action"  # changes something outside the platform


_LEAVES_THE_PLATFORM = {SideEffect.EXTERNAL_DISCLOSURE, SideEffect.EXTERNAL_ACTION}


class ToolSpec(Schema):
    name: ToolName
    description: NonEmpty
    input_model: type[BaseModel]
    output_model: type[BaseModel]
    side_effect: SideEffect
    timeout_s: PositiveFloat
    max_result_chars: PositiveInt  # longer results are cut with a visible marker
    retry: RetryPolicy = RetryPolicy()
    recipient: str | None = None  # who receives the data, for a tool that leaves the platform

    @model_validator(mode="after")
    def _names_the_recipient(self) -> Self:
        if self.needs_approval and not self.recipient:
            raise ValueError("a tool that sends something out must name who receives it")
        return self

    @property
    def needs_approval(self) -> bool:
        return self.side_effect in _LEAVES_THE_PLATFORM


class Condition(StrEnum):
    """When a skill applies. Code decides this before a run starts, so instructions never change midway."""

    ALWAYS = "always"
    LEGAL_QUESTION = "legal_question"
    PROVISION_COMPARISON = "provision_comparison"
    CONTRACT_REVIEW = "contract_review"
    REWORK = "rework"  # the fact checker sent claims back


class SkillManifest(Schema):
    """A skill as loaded from ``SKILL.md``: typed front matter plus the instructions below it."""

    name: SkillName
    description: NonEmpty
    activate_when: Annotated[frozenset[Condition], Field(min_length=1)]
    inputs: tuple[NonEmpty, ...]  # fields of the agent's input that it needs; empty if it works on any
    output_format: NonEmpty
    tools: frozenset[ToolName] = frozenset()
    on_error: Annotated[tuple[NonEmpty, ...], Field(min_length=1)]
    instructions: NonEmpty

    def applies(self, conditions: frozenset[Condition]) -> bool:
        return Condition.ALWAYS in self.activate_when or not self.activate_when.isdisjoint(conditions)


class ModelProfile(Schema):
    model: NonEmpty
    effort: Literal["low", "medium", "high", "xhigh", "max"]  # always explicit: API defaults differ by model
    max_output_tokens: PositiveInt
    timeout_s: PositiveFloat = 240  # for one call; the run and the task have their own limits


class AgentSpec(Schema):
    agent_id: AgentId
    role: NonEmpty
    model: ModelProfile | None  # None means the agent is ordinary code and calls no model
    skills: frozenset[SkillName] = frozenset()
    tools: frozenset[ToolName] = frozenset()
    input_model: type[BaseModel]
    output_model: type[BaseModel]
    budget: Budget
    retry: RetryPolicy = RetryPolicy()
    reads_untrusted: bool  # its context can contain uploaded or downloaded text


def wiring_errors(
    agents: Iterable[AgentSpec], tools: Iterable[ToolSpec], skills: Iterable[SkillManifest]
) -> list[str]:
    """Check the whole configuration at startup. The application refuses to start on any error."""
    agent_list, tool_list, skill_list = list(agents), list(tools), list(skills)
    tool_by_name = {tool.name: tool for tool in tool_list}
    skill_by_name = {skill.name: skill for skill in skill_list}
    ids = [agent.agent_id for agent in agent_list]

    errors = [
        f"agent {agent_id} is defined {ids.count(agent_id)} times"
        for agent_id in AgentId
        if ids.count(agent_id) != 1
    ]
    if len(tool_by_name) != len(tool_list):
        errors.append("two tools share a name")
    if len(skill_by_name) != len(skill_list):
        errors.append("two skills share a name")

    for agent in agent_list:
        name = agent.agent_id
        errors += [f"{name}: unknown tool {tool}" for tool in sorted(agent.tools - tool_by_name.keys())]
        errors += [f"{name}: unknown skill {skill}" for skill in sorted(agent.skills - skill_by_name.keys())]
        for skill in sorted(agent.skills & skill_by_name.keys()):
            extra = sorted(skill_by_name[skill].tools - agent.tools)
            if extra:
                errors.append(f"{name}: skill {skill} needs tools the agent may not use: {extra}")
            absent = sorted(set(skill_by_name[skill].inputs) - agent.input_model.model_fields.keys())
            if absent:
                errors.append(f"{name}: skill {skill} needs input the agent does not get: {absent}")
        if agent.reads_untrusted:
            errors += [
                f"{name}: reads untrusted text, so it may hold only reading tools, not {tool}"
                for tool in sorted(agent.tools & tool_by_name.keys())
                if tool_by_name[tool].side_effect is not SideEffect.READ
            ]
    return errors


# --- Messages between agents -------------------------------------------------------------------------


class Assignment(Schema):
    kind: Literal["assignment"] = "assignment"
    step_id: NonEmpty
    objective: NonEmpty


class RetrievalQuery(Schema):
    kind: Literal["retrieval_query"] = "retrieval_query"
    text: NonEmpty
    as_of: date
    languages: Annotated[tuple[Language, ...], Field(min_length=1)]
    act_id: ActId | None = None
    article: ArticleNumber | None = None
    limit: Annotated[int, Field(ge=1, le=50)] = 10


class ReworkRequest(Schema):
    """The fact checker's way to send claims back, with the reason for each."""

    kind: Literal["rework_request"] = "rework_request"
    reasons: Annotated[Mapping[str, NonEmpty], Field(min_length=1)]  # claim ID -> what is wrong
    cycle: Annotated[int, Field(ge=1, le=MAX_REWORK_CYCLES)]


class RunResult(Schema):
    kind: Literal["run_result"] = "run_result"
    outcome: Outcome
    failure: Failure | None = None
    usage: Usage
    event_seqs: tuple[PositiveInt, ...] = ()  # the state events this run produced

    @model_validator(mode="after")
    def _explains_a_bad_outcome(self) -> Self:
        if (self.outcome is Outcome.COMPLETED) != (self.failure is None):
            raise ValueError("a run gives a failure exactly when it did not complete")
        return self


Body = Annotated[Assignment | RetrievalQuery | ReworkRequest | RunResult, Field(discriminator="kind")]

_CLAIM_AUTHORS = {AgentId.LEGAL_ANALYST, AgentId.COMPLIANCE}
_SEARCHERS = {AgentId.LEGAL_RESEARCHER, AgentId.COMPLIANCE, AgentId.FACT_CHECKER}


class AgentMessage(Schema):
    message_id: NonEmpty
    task_id: NonEmpty
    sender: AgentId
    recipient: AgentId
    sent_at: AwareDatetime
    in_reply_to: str | None = None
    body: Body

    @model_validator(mode="after")
    def _follows_a_route(self) -> Self:
        """Only these routes exist, so two agents cannot start talking to each other indefinitely."""
        match self.body:
            case Assignment():
                allowed = self.sender is AgentId.ORCHESTRATOR and self.recipient is not AgentId.ORCHESTRATOR
            case RetrievalQuery():
                allowed = self.sender in _SEARCHERS and self.recipient is AgentId.RETRIEVAL
            case ReworkRequest():
                allowed = self.sender is AgentId.FACT_CHECKER and self.recipient in _CLAIM_AUTHORS
            case RunResult():
                allowed = self.in_reply_to is not None and self.sender is not self.recipient
        if not allowed:
            raise ValueError(f"{self.sender} may not send {self.body.kind} to {self.recipient}")
        return self


# --- Trace -------------------------------------------------------------------------------------------


class TraceSpan(Schema):
    """One timed piece of work. It holds identifiers, sizes and outcomes, never prompt or document text."""

    span_id: NonEmpty
    parent_id: str | None = None
    task_id: NonEmpty
    agent: AgentId | None
    kind: SpanKind
    name: NonEmpty
    started_at: AwareDatetime
    ended_at: AwareDatetime | None = None
    attempt: PositiveInt = 1
    failure: Failure | None = None
    usage: Usage = Usage()
    input_ref: str | None = None  # where the content is stored under access control
    output_ref: str | None = None
