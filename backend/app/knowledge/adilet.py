"""Rules for reading records of adilet.zan.kz, the official database of legislation.

Each rule comes from records observed in December 2026. docs/source-audit-adilet.md has the evidence.
"""

import re
from collections.abc import Iterable, Mapping
from datetime import date, datetime, time, timedelta, timezone

from pydantic import BaseModel, ConfigDict

from app.knowledge.source import SourceDocument, SourceEdition
from app.schemas.base import Language
from app.schemas.legal import ActStatus

SITE = "https://adilet.zan.kz"

# The source writes a calendar date as midnight at UTC+6 and still does so after Kazakhstan moved to
# UTC+5 in 2024. Converting with the Asia/Almaty time zone would give the day before for recent dates.
_SOURCE_OFFSET = timezone(timedelta(hours=6))

_STATUS = {
    "new": ActStatus.IN_FORCE,
    "upd": ActStatus.IN_FORCE,
    "err": ActStatus.IN_FORCE,  # not an error: the Constitution of 2026 and the Tax Code of 2025 have it
    "yts": ActStatus.REPEALED,
    "stp": ActStatus.TERMINATED,
}
# Copies that the site itself leaves out of its list of editions. The last one has a Cyrillic letter.
_NOT_AN_EDITION = frozenset({"bak", "del", "bак"})

_MONTHS = (  # as they appear in dates; Kazakh adds an ending, as in "қарашадағы"
    ("января", "қаңтар"),
    ("февраля", "ақпан"),
    ("марта", "наурыз"),
    ("апреля", "сәуір"),
    ("мая", "мамыр"),
    ("июня", "маусым"),
    ("июля", "шілде"),
    ("августа", "тамыз"),
    ("сентября", "қыркүйек"),
    ("октября", "қазан"),
    ("ноября", "қараша"),
    ("декабря", "желтоқсан"),
)
_WRITTEN_DATE = {
    # "от 23 ноября 2015 года"
    Language.RU: re.compile(r"\b(?P<day>\d{1,2})\s+(?P<month>[а-я]+)\s+(?P<year>\d{4})"),
    # "2015 жылғы 23 қарашадағы"
    Language.KZ: re.compile(r"\b(?P<year>\d{4})\s+ж\w*\.?\s+(?P<day>\d{1,2})\s+(?P<month>[а-яәғқңөұүһі]+)"),
}
_PRINTED_DATE = re.compile(r"\b(\d{2})\.(\d{2})\.(\d{4})\b")
_NO_NUMBER = frozenset({"", "б/н", "н/ж"})


class Record(BaseModel):
    """The fields of an act's record that we use. Their names mean less than they promise."""

    model_config = ConfigDict(extra="ignore", frozen=True)

    id: str
    group_number: str
    language: Language
    status: str | None
    end_date: str  # the date of this edition
    title_ru: str  # the title in the language of the record, Kazakh included
    official_name: str
    adoption_number: str | None
    document_type_name_ru: str
    document_type_name_kz: str
    text_content: str


def law_id(number: str, adopted: date) -> str:
    """The site's ID of a law. Law 350-VIII of 14 July 2026 is Z2600000350."""
    return f"Z{adopted:%y}{int(number.split('-')[0]):08d}"


def first_published(record: Mapping[str, object], adopted: date) -> date | None:
    """The day of the first official publication. The record lists newspapers and the electronic one."""
    reference = str(record.get("publication_reference") or "")
    if written_date(str(record.get("official_name")), Language.RU) != adopted:
        return None  # another act, or a name in a new form
    days = [date(int(year), int(month), int(day)) for day, month, year in _PRINTED_DATE.findall(reference)]
    return min((day for day in days if day >= adopted), default=None)


def parse_source_date(value: str) -> date:
    moment = datetime.fromisoformat(value)
    if moment.tzinfo is None:
        raise ValueError(f"the date has no time zone: {value}")
    local = moment.astimezone(_SOURCE_OFFSET)
    if local.time() != time():
        raise ValueError(f"not a calendar date in the source's format: {value}")
    return local.date()


def status_from_code(code: str | None) -> ActStatus:
    """A code we have never seen is unknown, not in force."""
    return _STATUS.get(code or "", ActStatus.UNKNOWN)


def written_date(text: str, language: Language) -> date | None:
    """The first date written in words, as in "23 ноября 2015 года"."""
    pattern = _WRITTEN_DATE.get(language)
    for found in pattern.finditer(text.lower()) if pattern else ():
        for number, names in enumerate(_MONTHS, start=1):
            if found["month"].startswith(names):
                return date(int(found["year"]), number, int(found["day"]))
    return None


def document_from_record(data: Mapping[str, object], retrieved_at: datetime) -> SourceDocument:
    record = Record.model_validate(data)
    kazakh = record.language is Language.KZ
    number = (record.adoption_number or "").strip()
    return SourceDocument.model_validate(
        {
            "document_id": record.id,
            "act_id": record.group_number,
            "language": record.language,
            "edition_date": parse_source_date(record.end_date),
            "status": status_from_code(record.status),
            "title": record.title_ru,
            "act_type": record.document_type_name_kz if kazakh else record.document_type_name_ru,
            "act_number": None if number.lower() in _NO_NUMBER else number,
            # The field adoption_date is empty for some acts and wrong for the Civil Code.
            "adoption_date": written_date(record.official_name, record.language),
            "html": record.text_content,
            "source_url": f"{SITE}/{record.language}/docs/{record.group_number}",
            "retrieved_at": retrieved_at,
        }
    )


def editions_from_rows(rows: Iterable[Mapping[str, object]]) -> tuple[SourceEdition, ...]:
    """The answer of ``/api/documents/{id}/versions``, without backups."""
    return tuple(
        edition_from_row(row) for row in rows if str(row["status"]).strip().lower() not in _NOT_AN_EDITION
    )


def edition_from_row(row: Mapping[str, object]) -> SourceEdition:
    return SourceEdition.model_validate(
        {
            "document_id": row["document_id"],
            "edition_date": parse_source_date(str(row["revision_date"])),
            "is_current": row["is_current"],
            "status": status_from_code(str(row["status"])),
        }
    )


def records_for(editions: Iterable[SourceEdition], as_of: date) -> tuple[SourceEdition, ...]:
    """The records of the edition that applied on ``as_of``: the latest one dated on or before it.

    Several records can share that date and still differ in wording. The one marked current wins. If
    none is, all are returned, and the importer has to compare their texts article by article.
    """
    past = [edition for edition in editions if edition.edition_date <= as_of]
    if not past:
        return ()
    latest = max(edition.edition_date for edition in past)
    same_date = tuple(edition for edition in past if edition.edition_date == latest)
    return tuple(edition for edition in same_date if edition.is_current) or same_date
