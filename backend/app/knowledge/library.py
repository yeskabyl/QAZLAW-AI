"""What the importer hands over to our copy of the legislation, and what it gets back."""

import hashlib
import json
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from enum import StrEnum

from app.knowledge.act import ParsedAct, ParsedArticle
from app.knowledge.source import SourceDocument
from app.schemas.base import Language
from app.schemas.legal import ActStatus


class Outcome(StrEnum):
    IMPORTED = "imported"
    UNCHANGED = "unchanged"
    REFUSED = "refused"  # the text failed a check, so the old edition stays
    UNAVAILABLE = "unavailable"


@dataclass(frozen=True)
class ImportResult:
    """One line of the import report."""

    act_id: str
    language: Language
    outcome: Outcome
    edition_date: date | None = None
    articles: int = 0
    new_articles: int = 0  # texts that we did not have in any edition
    problems: tuple[str, ...] = ()  # why it was refused
    warnings: tuple[str, ...] = ()  # imported, but a person should look


@dataclass(frozen=True)
class StoredEdition:
    edition_id: str
    document_id: str
    edition_date: date
    content_sha256: str
    reading: int
    active: bool


@dataclass(frozen=True)
class Passage:
    text: str
    vector: Sequence[float]


@dataclass(frozen=True)
class NewEdition:
    document: SourceDocument
    parsed: ParsedAct
    applies_since: date | None
    conflicting: frozenset[str] = frozenset()  # articles with another wording in a record of the same date

    @property
    def content_sha256(self) -> str:
        return content_hash(self.document)

    @property
    def out_of_force_since(self) -> date | None:
        """The last record of a repealed act is dated with the day on which it lost force."""
        ended = self.document.status in (ActStatus.REPEALED, ActStatus.TERMINATED)
        return self.document.edition_date if ended else None


def content_hash(document: SourceDocument) -> str:
    return hashlib.sha256(document.html.encode()).hexdigest()


def article_id(act_id: str, language: Language, article: ParsedArticle) -> str:
    """The same words of the same article have one ID in every edition, so they are stored once."""
    parts = [act_id, language.value, article.number, article.title, article.text]
    return hashlib.sha256(json.dumps(parts, ensure_ascii=False).encode()).hexdigest()
