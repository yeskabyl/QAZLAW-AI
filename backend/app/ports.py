"""What the core needs from the outside world.

Adapters implement these protocols and are passed in at startup. The core never imports an adapter, so
a test can replace the database or the legal source with an in-memory version.

The port to the language model is in ``harness/model.py``, next to the only code that uses it.
"""

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from enum import StrEnum
from typing import Protocol

from app.harness.contracts import AgentMessage, RetrievalQuery, TraceSpan
from app.knowledge.act import ParsedArticle
from app.knowledge.library import ImportResult, NewEdition, Passage, StoredEdition
from app.knowledge.source import SourceDocument, SourceEdition
from app.schemas.base import ActId, Language, NonEmpty, Schema
from app.schemas.contract import ParsedContract, Rejection
from app.schemas.legal import ActStatus, Evidence, Notice, SearchHit
from app.schemas.state import RecordedEvent, TaskRequest, TaskState


class LegalSource(Protocol):
    """A publisher of legislation. Raises ``SourceUnavailable`` instead of returning partial data."""

    async def current(self, act_id: str, language: Language) -> SourceDocument: ...

    async def editions(self, document_id: str) -> Sequence[SourceEdition]:
        """All editions of the act that this document belongs to, in the same language."""
        ...

    async def fetch(self, document_id: str) -> SourceDocument: ...

    async def published(self, number: str, adopted: date) -> date | None:
        """When a law was first officially published. None if the source does not say it (yet)."""
        ...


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

    def embed_passages(self, texts: Sequence[str]) -> Sequence[Sequence[float]]:
        """Raises ``PassageTooLong`` rather than read a text only in part."""
        ...

    def embed_queries(self, texts: Sequence[str]) -> Sequence[Sequence[float]]: ...


class LawLibrary(Protocol):
    """The writing side of our copy of the legislation. Only the importer uses it."""

    async def editions(self, act_id: str, language: Language) -> Sequence[StoredEdition]:
        """What we have, the oldest first."""
        ...

    async def numbers(self, edition_id: str) -> frozenset[str]:
        """The article numbers of a stored edition."""
        ...

    async def without_vectors(self, article_ids: Iterable[str], model_id: str) -> frozenset[str]:
        """Those of the articles that this model has not read yet."""
        ...

    async def add_articles(
        self,
        act_id: str,
        language: Language,
        articles: Mapping[str, tuple[ParsedArticle, Sequence[Passage]]],
        model_id: str,
    ) -> None:
        """Store texts by their ID. They stay invisible until an edition contains them."""
        ...

    async def publish(self, edition: NewEdition, days: Iterable[date]) -> None:
        """Make an edition visible, in one transaction. ``days``: when an edition starts, by the source."""
        ...

    async def checked(
        self, edition_id: str, status: ActStatus, at: datetime, notices: Mapping[str, Sequence[Notice]]
    ) -> None:
        """The source still has this edition as the current one. ``notices`` by article number."""
        ...

    async def doubt(self, edition_id: str, since: date) -> None:
        """The source has something newer that we could not import."""
        ...

    async def set_start(self, act_id: str, start: date | None) -> None: ...

    async def start_of(self, act_id: str) -> date | None: ...

    async def report(self, result: ImportResult) -> None: ...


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

    async def parse(self, document_id: str) -> ParsedContract:
        """With personal data already hidden. Repeating it is cheap, because the result is stored.

        Raises ``ContractRejected``.
        """
        ...


class ContractRejected(Exception):
    """This file cannot be reviewed. Trying again does not help."""

    def __init__(self, reason: Rejection) -> None:
        super().__init__(reason.value)
        self.reason = reason


class SourceUnavailable(Exception):
    """The legal source did not answer, or answered in a form we do not recognise."""


class PassageTooLong(Exception):
    """The embedding model would read only a part of the text."""


class SearchUnavailable(Exception):
    """Our copy of the legislation cannot be searched, for example because the model files are missing."""


class ConcurrentWrite(Exception):
    """Another writer appended an event first. Read the new events and try again."""


class StoreUnavailable(Exception):
    """The database does not answer. The work can be repeated later; nothing is wrong with the task."""


class ReaderUnavailable(StoreUnavailable):
    """The container that reads uploaded files does not answer. Everything else is as with the database."""
