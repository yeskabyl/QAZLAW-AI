"""Stand-ins for the model, the database and the trace.

``ScriptedModel`` plays a model from a script. It also checks every request the way the API would, so a
test fails if the runtime edits the history or leaves a tool call without an answer.
"""

import asyncio
import hashlib
import json
from collections.abc import Callable, Iterable, Sequence
from datetime import date
from itertools import pairwise
from typing import Any

from anthropic.types.beta import BetaMessage, BetaMessageParam
from pydantic import BaseModel

from app.harness.contracts import AgentMessage, RetrievalQuery, TraceSpan
from app.harness.limits import Meter
from app.harness.model import ModelRequest
from app.harness.session import TaskSession
from app.ports import ConcurrentWrite, ContractRejected, CoveredAct
from app.schemas.base import Language
from app.schemas.contract import ParsedContract, Rejection
from app.schemas.legal import Evidence, SearchHit
from app.schemas.run import Budget
from app.schemas.state import (
    RUNTIME,
    RecordedEvent,
    StatusChanged,
    TaskRequest,
    TaskState,
    TaskStatus,
    replay,
)
from tests.unit.builders import NOW, TODAY

AMPLE = Budget(
    max_turns=50, max_tool_calls=50, max_input_tokens=10**7, max_output_tokens=10**6, max_seconds=600
)


def message(
    content: list[dict[str, Any]], stop: str, input_tokens: int = 100, output_tokens: int = 50
) -> BetaMessage:
    return BetaMessage.model_validate(
        {
            "id": "msg",
            "type": "message",
            "role": "assistant",
            "model": "scripted",
            "content": content,
            "stop_reason": stop,
            "usage": {"input_tokens": input_tokens, "output_tokens": output_tokens},
        }
    )


def says(result: BaseModel | str, stop: str = "end_turn", **usage: int) -> BetaMessage:
    text = result if isinstance(result, str) else result.model_dump_json()
    return message([{"type": "text", "text": text}], stop, **usage)


def uses(*calls: tuple[str, dict[str, Any]], stop: str = "tool_use", **usage: int) -> BetaMessage:
    blocks = [
        {"type": "tool_use", "id": f"call-{number}-{name}", "name": name, "input": arguments}
        for number, (name, arguments) in enumerate(calls)
    ]
    return message(blocks, stop, **usage)


type Turn = BetaMessage | Exception | Callable[[ModelRequest], BetaMessage | Exception]


class ScriptedModel:
    """Gives the next reply of its script. A function in the script is asked for its reply each time."""

    def __init__(self, *script: Turn, repeat: bool = False, delay_s: float = 0) -> None:
        self.requests: list[ModelRequest] = []
        self._script = list(script)
        self._repeat = repeat
        self._delay_s = delay_s
        self._histories: dict[str, list[str]] = {}

    async def send(self, request: ModelRequest) -> BetaMessage:
        self._check(request)
        self.requests.append(request)
        await asyncio.sleep(self._delay_s)
        assert self._script, "the model was called more often than the script allows"
        turn = self._script[0] if self._repeat else self._script.pop(0)
        reply = turn if isinstance(turn, BetaMessage | Exception) else turn(request)
        if isinstance(reply, Exception):
            raise reply
        return reply

    @property
    def left(self) -> int:
        return len(self._script)

    def _check(self, request: ModelRequest) -> None:
        messages = [_plain(item) for item in request.messages]
        assert messages[0]["role"] == "user"
        assert messages[-1]["role"] == "user"
        for before, after in pairwise(messages):
            asked = {block["id"] for block in _blocks(before) if block["type"] == "tool_use"}
            answered = {block["tool_use_id"] for block in _blocks(after) if block["type"] == "tool_result"}
            assert asked == answered, "every tool call needs exactly one answer"
        history = [json.dumps(item, sort_keys=True, default=str) for item in messages]
        key = request.system + history[0]
        known = self._histories.get(key, [])
        assert history[: len(known)] == known, "the history was edited"
        self._histories[key] = history


def _plain(item: BetaMessageParam) -> dict[str, Any]:
    content: Any = item["content"]
    if not isinstance(content, str):
        content = [
            block.model_dump(mode="json") if isinstance(block, BaseModel) else dict(block)
            for block in content
        ]
    return {"role": item["role"], "content": content}


def _blocks(item: dict[str, Any]) -> list[dict[str, Any]]:
    return item["content"] if isinstance(item["content"], list) else []


class MemoryStore:
    def __init__(self, request: TaskRequest | None = None) -> None:
        self.request = request or question()
        self.log: list[RecordedEvent] = []

    async def create(self, task_id: str, owner_id: str, request: TaskRequest) -> None:
        raise NotImplementedError

    async def load(self, task_id: str) -> TaskState:
        return replay(TaskState(task_id=task_id, request=self.request), self.log)

    async def append(self, events: Sequence[RecordedEvent]) -> None:
        if events[0].seq != len(self.log) + 1:
            raise ConcurrentWrite
        self.log.extend(events)

    async def events(self, task_id: str, after: int = 0) -> Sequence[RecordedEvent]:
        return self.log[after:]


class MemoryJournal:
    def __init__(self) -> None:
        self.spans: list[TraceSpan] = []
        self.messages: list[AgentMessage] = []
        self.contents: dict[str, str] = {}

    async def record_span(self, span: TraceSpan) -> None:
        self.spans.append(span)

    async def record_message(self, message: AgentMessage) -> None:
        self.messages.append(message)

    async def keep(self, task_id: str, content: str) -> str:
        ref = hashlib.sha256(content.encode()).hexdigest()
        self.contents[ref] = content
        return ref

    def of_kind(self, kind: str) -> list[TraceSpan]:
        return [span for span in self.spans if span.kind == kind]


class FakeLaw:
    """A tiny copy of the law. It returns everything it has and remembers what it was asked."""

    def __init__(self, *articles: Evidence) -> None:
        self.articles = {item.evidence_id: item for item in articles}
        self.today: dict[str, Evidence | None] = {}  # articles that read differently today, or are gone
        self.asked: list[RetrievalQuery | tuple[str, str, Language, date]] = []
        self.fails: Exception | None = None

    async def acts(self, language: Language) -> Sequence[CoveredAct]:
        titles = {item.edition.act_id: item.act_title for item in self.articles.values()}
        return [CoveredAct(act_id=act_id, title=title) for act_id, title in titles.items()]

    async def search(self, query: RetrievalQuery) -> Sequence[SearchHit]:
        self.asked.append(query)
        if self.fails:
            raise self.fails
        return [SearchHit(evidence=item) for item in self.articles.values()][: query.limit]

    async def article(self, act_id: str, article: str, language: Language, as_of: date) -> Evidence | None:
        self.asked.append((act_id, article, language, as_of))
        if as_of == TODAY and article in self.today:
            return self.today[article]
        for item in self.articles.values():
            if (item.edition.act_id, item.article, item.edition.language) == (act_id, article, language):
                return item
        return None

    @property
    def queries(self) -> list[RetrievalQuery]:
        return [item for item in self.asked if isinstance(item, RetrievalQuery)]


class FakeContracts:
    """The parser. What it does not know was deleted."""

    def __init__(self, **known: ParsedContract | Rejection) -> None:
        self.known: dict[str, ParsedContract | Rejection] = dict(known)
        self.asked: list[str] = []

    async def parse(self, document_id: str) -> ParsedContract:
        self.asked.append(document_id)
        found = self.known.get(document_id, Rejection.DELETED)
        if isinstance(found, Rejection):
            raise ContractRejected(found)
        return found


def question(text: str = "How long may a review period be?") -> TaskRequest:
    return TaskRequest(text=text, reply_language=Language.RU, as_of=TODAY)


async def running_session(
    budget: Budget = AMPLE, events: Iterable[RecordedEvent] = (), request: TaskRequest | None = None
) -> tuple[TaskSession, MemoryStore, MemoryJournal]:
    """A task that a worker has just started."""
    store, journal = MemoryStore(request), MemoryJournal()
    store.log.extend(events)
    state = await store.load("t1")
    session = TaskSession(state, store, journal, Meter(budget, used=state.used), clock=lambda: NOW)
    if not store.log:
        await session.record((RUNTIME, StatusChanged(status=TaskStatus.RUNNING, reason="started")))
    return session, store, journal
