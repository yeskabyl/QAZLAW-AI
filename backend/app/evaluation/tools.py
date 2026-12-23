"""Metric 8, tool execution reliability: do the tools work, and does every failure end as it should?

The first part calls the two real tools on the real legislation, through the same engine as the agents do. The
second part breaks a tool in six ways. A failure has to reach the model as an error. It must never look like
"nothing was found", because an agent would then write that there is no such rule.
"""

import asyncio
import random
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from datetime import date

from pydantic import ValidationError

from app.agents.retrieval import RetrievalAgent
from app.agents.views import EvidenceView
from app.database.law_index import Place, PostgresLawIndex
from app.evaluation.memory import MemoryJournal, start
from app.evaluation.results import Origin, Result, share_of
from app.evaluation.search import SearchCase
from app.harness.contracts import AgentSpec, RetryPolicy, SideEffect, ToolSpec
from app.harness.tools import Tool, ToolContext, ToolEngine, ToolFailed, ToolReply
from app.orchestration.workflow import QUESTION
from app.schemas.base import AgentId, Language, NonEmpty, Schema
from app.schemas.run import Failure
from app.schemas.state import TaskRequest
from app.tools.law import LawResult, law_tools

METRIC = "8. Tool execution reliability"
_LOOKUPS = 60
_SEARCHES = 40


class _Word(Schema):
    word: NonEmpty


class Caller:
    """An agent that may use the given tools, with a task of its own."""

    def __init__(self, tools: Sequence[Tool], as_of: date) -> None:
        self._engine = ToolEngine(tools)
        self._request = TaskRequest(text="A measurement.", reply_language=Language.RU, as_of=as_of)
        self._agent = AgentSpec(
            agent_id=AgentId.LEGAL_RESEARCHER,
            role="measurement",
            model=None,
            tools=frozenset(tool.spec.name for tool in tools),
            input_model=TaskRequest,
            output_model=_Word,
            budget=QUESTION,
            reads_untrusted=False,
        )

    async def call(self, name: str, arguments: object) -> tuple[ToolReply, int]:
        """The reply, and how many times the tool was tried."""
        journal = MemoryJournal()
        session = await start(self._request, QUESTION, journal)
        async with session.tracer.span("agent_run", "measurement") as span:
            reply = await self._engine.call(self._agent, name, arguments, session, span)
        return reply, len(journal.of_kind("tool_call"))


async def measure_tools(law: PostgresLawIndex, questions: Sequence[SearchCase], as_of: date) -> list[Result]:
    chance = random.Random(1)
    caller = Caller(law_tools(RetrievalAgent(law)), as_of)

    async def finds(place: Place, language: Language) -> bool:
        act_id, article = place
        arguments = {"act_id": act_id, "article": article, "language": language.value}
        reply, _ = await caller.call("get_article", arguments)
        results = _results(reply)
        return [(item.article, item.complete) for item in results] == [(article, True)]

    async def answers(case: SearchCase) -> bool:
        arguments = {"text": case.text, "languages": ["rus", "kaz"], "act_id": None, "limit": 5}
        reply, _ = await caller.call("search_law", arguments)
        return bool(_results(reply))

    lookups = []
    for language in (Language.RU, Language.KZ):
        places = sorted({item.place for item in await law.passages(language, as_of)})
        chosen = chance.sample(places, min(_LOOKUPS // 2, len(places)))
        lookups += [await finds(place, language) for place in chosen]
    asked = chance.sample(list(questions), min(_SEARCHES, len(questions)))
    searches = [await answers(case) for case in asked]
    return [
        _result("get_article returns the whole article that was asked for", Origin.LAW, lookups),
        _result("search_law answers a question with articles", Origin.AI, searches),
        await measure_failures(as_of),
    ]


def _results(reply: ToolReply) -> Sequence[EvidenceView]:
    """Nothing for an error, and nothing for a result that was cut: an agent could not use it either."""
    try:
        return LawResult.model_validate_json(reply.text).results
    except ValidationError:
        return ()


def _result(what: str, origin: Origin, hits: Sequence[bool]) -> Result:
    count, share = share_of(hits)
    return Result(metric=METRIC, what=what, origin=origin, count=count, share=share, target=1)


# --- Tools that break ------------------------------------------------------------------------------------

type _Run = Callable[[_Word, ToolContext], Awaitable[_Word]]


@dataclass(frozen=True)
class _Broken:
    run: _Run
    expected: Failure | None
    tries: int
    word: object = "x"
    name: str = "echo"


def _broken() -> list[_Broken]:
    left = [ToolFailed(Failure.UNAVAILABLE, "Not now.")]

    async def once(word: _Word, _: ToolContext) -> _Word:
        if left:
            raise left.pop()
        return word

    async def never(_: _Word, __: ToolContext) -> _Word:
        raise ToolFailed(Failure.UNAVAILABLE, "Not now.")

    async def hangs(word: _Word, _: ToolContext) -> _Word:
        await asyncio.sleep(60)
        return word

    async def damaged(_: _Word, __: ToolContext) -> _Word:
        return _Word.model_construct(word="")

    async def forbidden(_: _Word, __: ToolContext) -> _Word:
        raise AssertionError("this tool must not run")

    return [
        _Broken(once, None, tries=2),
        _Broken(never, Failure.UNAVAILABLE, tries=2),
        _Broken(hangs, Failure.TIMEOUT, tries=2),
        _Broken(damaged, Failure.INVALID_OUTPUT, tries=2),
        _Broken(forbidden, Failure.INVALID_INPUT, tries=1, word=""),
        _Broken(forbidden, Failure.PERMISSION_DENIED, tries=1, name="another"),
    ]


async def measure_failures(as_of: date) -> Result:
    spec = ToolSpec(
        name="echo",
        description="Returns the word.",
        input_model=_Word,
        output_model=_Word,
        side_effect=SideEffect.READ,
        timeout_s=0.05,
        max_result_chars=100,
        retry=RetryPolicy(max_attempts=2, base_delay_s=0.001),
    )
    ended_well = []
    for case in _broken():
        reply, tries = await Caller([Tool(spec, case.run)], as_of).call(case.name, {"word": case.word})
        looks_like_a_result = reply.text.startswith("{")
        ended_well.append(
            (reply.failure, tries, looks_like_a_result) == (case.expected, case.tries, case.expected is None)
        )
    what = "a broken tool ends with the right error, after the right number of tries"
    return _result(what, Origin.INVENTED, ended_well)
