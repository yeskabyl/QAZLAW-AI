"""From an uploaded file to clauses without personal data. Implements ``ContractParser``.

The result is stored encrypted with the document, together with the original text and the table of hidden
values. Only the masked part ever leaves this module towards the agents.
"""

import asyncio
import hashlib
import re
from collections.abc import Callable, Mapping, Sequence
from datetime import date

from app.database.documents import PostgresDocuments
from app.documents.clauses import split
from app.documents.files import FileKind
from app.documents.masking import Masked, mask
from app.documents.process import ReadText, read_file
from app.ports import ContractRejected
from app.schemas.base import Schema
from app.schemas.contract import Clause, ParsedContract, Rejection

MAX_CHARS = 120_000  # about 60 pages; more would not fit into the budget of one task
MAX_CLAUSES = 400


class StoredContract(Schema):
    original: ParsedContract
    masked: ParsedContract
    values: Mapping[str, str]  # placeholder -> what it stands for


type ReadFile = Callable[[FileKind, bytes], ReadText]


class DocumentParser:
    def __init__(self, documents: PostgresDocuments, read: ReadFile = read_file) -> None:
        self._documents = documents
        self._read = read

    async def parse(self, document_id: str) -> ParsedContract:
        if (known := await self.stored(document_id)) is not None:
            return known.masked
        file = await self._documents.file(document_id)
        if file is None:
            raise ContractRejected(Rejection.DELETED)
        contract = await asyncio.to_thread(self._work_out, document_id, *file)
        if not await self._documents.keep_parsed(document_id, contract.model_dump_json().encode()):
            raise ContractRejected(Rejection.DELETED)
        return contract.masked

    async def stored(self, document_id: str) -> StoredContract | None:
        """With the personal data: only for the owner of the document."""
        found = await self._documents.parsed(document_id)
        return StoredContract.model_validate_json(found) if found else None

    def _work_out(self, document_id: str, kind: FileKind, data: bytes) -> StoredContract:
        return contract_from(document_id, self._read(kind, data))


def contract_from(document_id: str, read: ReadText) -> StoredContract:
    text = "\n".join(line.text for line in read.lines)
    if len(text) > MAX_CHARS:
        raise ContractRejected(Rejection.TOO_LONG)
    if _is_garbled(text):
        raise ContractRejected(Rejection.GARBLED)
    found = split(read.lines)
    if len(found.clauses) > MAX_CLAUSES:
        raise ContractRejected(Rejection.TOO_LONG)
    original = ParsedContract(
        document_id=document_id,
        text_sha256=hashlib.sha256(text.encode()).hexdigest(),
        languages=found.languages,
        clauses=found.clauses,
        masked=False,
        dated=date_of(text[:_BEGINNING]),
        warnings=tuple(sorted({*read.warnings, *found.warnings})),
    )
    hidden = _masked(found.clauses)
    clauses = tuple(_with_texts(found.clauses, hidden.texts))
    return StoredContract(
        original=original,
        masked=original.model_copy(update={"clauses": clauses, "masked": True}),
        values=hidden.values,
    )


_FIELDS = 3  # text, heading and part of a clause: each can contain a name


def _masked(clauses: Sequence[Clause]) -> Masked:
    return mask([field or "" for item in clauses for field in (item.text, item.heading, item.part)])


def _with_texts(clauses: Sequence[Clause], texts: Sequence[str]) -> list[Clause]:
    return [
        item.model_copy(
            update={"text": texts[at], "heading": texts[at + 1] or None, "part": texts[at + 2] or None}
        )
        for item, at in zip(clauses, range(0, len(texts), _FIELDS), strict=True)
    ]


def _is_garbled(text: str) -> bool:
    """Letters without a known meaning, or Cyrillic text that comes out as "Äîãîâîð"."""
    letters = [letter for letter in text if not letter.isspace()]
    unknown = sum(letter == "\ufffd" or "\ue000" <= letter <= "\uf8ff" or letter < " " for letter in letters)
    western = sum("\u00c0" <= letter <= "\u00ff" for letter in letters)
    return max(unknown, western) * 10 > len(letters)


# --- The date of the contract ----------------------------------------------------------------------------

_BEGINNING = 600  # characters; later dates belong to passports and deadlines
_MONTHS = {
    name: number
    for number, names in enumerate(
        (
            ("январ", "қаңтар", "january"),
            ("феврал", "ақпан", "february"),
            ("март", "наурыз", "march"),
            ("апрел", "сәуір", "april"),
            ("ма", "мамыр", "may"),
            ("июн", "маусым", "june"),
            ("июл", "шілде", "july"),
            ("август", "тамыз", "august"),
            ("сентябр", "қыркүйек", "september"),
            ("октябр", "қазан", "october"),
            ("ноябр", "қараша", "november"),
            ("декабр", "желтоқсан", "december"),
        ),
        start=1,
    )
    for name in names
}
_MONTH = "|".join(sorted(_MONTHS, key=len, reverse=True))
_DATE = re.compile(
    r"\b(?P<d1>\d{1,2})[./](?P<m1>\d{1,2})[./](?P<y1>20\d\d|19\d\d)\b"
    rf"|\b(?P<d2>\d{{1,2}})[»\"”]?\s+(?P<m2>{_MONTH})[а-яa-z]*\s+(?P<y2>20\d\d|19\d\d)\b"
    rf"|\b(?P<y3>20\d\d|19\d\d)\s*(?:жылғы|ж\.)\s*[«\"“]?(?P<d3>\d{{1,2}})[»\"”]?\s+(?P<m3>{_MONTH})",
    re.IGNORECASE,
)


def date_of(text: str) -> date | None:
    """The first date in the beginning of a contract."""
    for found in _DATE.finditer(text):
        day, month, year = (
            next(found[f"{part}{form}"] for form in (1, 2, 3) if found[f"{part}{form}"]) for part in "dmy"
        )
        number = int(month) if month.isdigit() else _MONTHS[month.lower()]
        try:
            return date(int(year), number, int(day))
        except ValueError:
            continue
    return None
