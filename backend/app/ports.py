"""What the core needs from the outside world.

Adapters implement these protocols and are passed in at startup. The core never imports an adapter, so
a test can replace the database or the legal source with an in-memory version.

The port to the language model is in ``harness/model.py``, next to the only code that uses it.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime
from enum import StrEnum
from typing import Protocol

from app.harness.contracts import AgentMessage, RetrievalQuery, TraceSpan
from app.knowledge.source import SourceDocument, SourceEdition
from app.schemas.base import ActId, Language, NonEmpty, Schema
from app.schemas.contract import ParsedContract
from app.schemas.legal import Evidence, SearchHit
from app.schemas.state import RecordedEvent, TaskRequest, TaskState


class LegalSource(Protocol):
    """A publisher of legislation. Raises ``SourceUnavailable`` instead of returning partial data."""

    async def current(self, act_id: str, language: Language) -> SourceDocument: ...

    async def editions(self, document_id: str) -> Sequence[SourceEdition]:
        """All editions of the act that this document belongs to, in the same language."""
        ...

    async def fetch(self, document_id: str) -> SourceDocument: ...


class CoveredAct(Schema):
    """An act that our copy contains, with the title of its newest edition."""

    act_id: ActId
    title: NonEmpty


class LawIndex(Protocol):
    """Our searchable copy of the legislation."""

    async def acts(self, language: Language) -> Sequence[CoveredAct]: ...

    async def search(self, query: RetrievalQuery) -> Sequence[SearchHit]:
        """Best matches first, each in the edition that applied on ``query.as_of``."""
        ...

    async def article(self, act_id: str, article: str, language: Language, as_of: date) -> Evidence | None:
        """Exact lookup. ``None`` means our copy has no such article, not that the law has none."""
        ...


class Embedder(Protocol):
    @property
    def model_id(self) -> str:
        """Name and version. Stored with every vector, so vectors of two models are never compared."""
        ...

    def embed_passages(self, texts: Sequence[str]) -> Sequence[Sequence[float]]: ...

    def embed_queries(self, texts: Sequence[str]) -> Sequence[Sequence[float]]: ...


class TaskStore(Protocol):
    """The append-only event log of every task."""

    async def create(self, task_id: str, owner_id: str, request: TaskRequest) -> None:
        """Store the request and queue it, in one transaction."""
        ...

    async def load(self, task_id: str) -> TaskState: ...

    async def append(self, events: Sequence[RecordedEvent]) -> None:
        """Store all events of one task or none. Raises ``ConcurrentWrite`` if a sequence number is taken."""
        ...

    async def events(self, task_id: str, after: int = 0) -> Sequence[RecordedEvent]:
        """Events with a sequence number above ``after``: for resuming and for the live stream."""
        ...


@dataclass(frozen=True)
class ClaimedTask:
    task_id: str
    attempts: int  # how often it was taken, this time included, since it last ended in an orderly way


class Lease(StrEnum):
    HELD = "held"
    CANCEL_REQUESTED = "cancel_requested"
    LOST = "lost"  # another worker may have the task now, so this one must stop


class TaskQueue(Protocol):
    async def claim(self, worker_id: str, lease_s: float) -> ClaimedTask | None: ...

    async def renew(self, task_id: str, worker_id: str, lease_s: float) -> Lease: ...

    async def release(self, task_id: str, worker_id: str, resume_at: datetime | None) -> None:
        """Give the task back. ``None`` means that there is nothing left to do."""
        ...


class Journal(Protocol):
    """The trace: what ran, what was said between agents, and the content they read and wrote."""

    async def record_span(self, span: TraceSpan) -> None: ...

    async def record_message(self, message: AgentMessage) -> None: ...

    async def keep(self, task_id: str, content: str) -> str:
        """Store content encrypted and return a reference to it."""
        ...


class ContractParser(Protocol):
    """Turns an uploaded file into clauses. Runs in a separate, limited process: the file is untrusted."""

    async def parse(self, document_id: str) -> ParsedContract: ...


class SourceUnavailable(Exception):
    """The legal source did not answer, or answered in a form we do not recognise."""


class ConcurrentWrite(Exception):
    """Another writer appended an event first. Read the new events and try again."""


class StoreUnavailable(Exception):
    """The database does not answer. The work can be repeated later; nothing is wrong with the task."""
