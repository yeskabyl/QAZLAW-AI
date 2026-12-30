"""Legislation as evidence: editions, provisions, quotes, and whether a text was in force."""

import re
import unicodedata
from collections.abc import Mapping
from datetime import date, timedelta
from enum import StrEnum
from typing import Annotated

from pydantic import AwareDatetime, HttpUrl, StringConstraints

from app.schemas.base import ActId, ArticleNumber, Language, NonEmpty, Schema, Sha256


class ActStatus(StrEnum):
    IN_FORCE = "in_force"
    REPEALED = "repealed"
    TERMINATED = "terminated"
    UNKNOWN = "unknown"


class EditionRef(Schema):
    """One published text of an act in one language.

    The hash belongs to the identity: adilet has corrected the text of an edition without changing
    its date, so act + language + date does not identify a text.
    """

    act_id: ActId
    language: Language
    edition_date: date
    content_sha256: Sha256


class Notice(Schema):
    """The publisher's remark about when, or to whom, the text of an article applies.

    ``effective_from`` is set only when the notice announces that the wording printed here will change
    on a stated date. Every other notice (suspended, starts after another law does, applies only to
    some towns, under constitutional review) leaves it empty, and a person has to read the notice.
    ``applies_from`` is the opposite case: the source already prints a wording that applies only from
    that date. ``only_information`` marks the ones that take nothing away from the text, such as a ruling
    that found it constitutional.
    """

    text: NonEmpty
    effective_from: date | None = None
    applies_from: date | None = None
    only_information: bool = False


class Evidence(Schema):
    """One article as retrieved. Agents refer to it by ID and never retype its number or URL."""

    evidence_id: NonEmpty
    edition: EditionRef
    act_title: NonEmpty
    act_type: NonEmpty
    act_number: str | None
    adoption_date: date | None
    effective_date: date | None  # when the act itself started to apply; often months after adoption
    headings: tuple[NonEmpty, ...] = ()  # titles of the section and chapter around the article
    article: ArticleNumber
    article_title: str
    text: NonEmpty
    source_url: HttpUrl
    retrieved_at: AwareDatetime
    status: ActStatus
    status_checked_at: AwareDatetime
    out_of_force_since: date | None = None
    next_edition_date: date | None = None  # set when the source lists a later edition than this one
    notices: tuple[Notice, ...] = ()
    # The source holds another wording of this article for the same date, in a second record or in the other
    # language.
    conflicting_record: bool = False


class SearchHit(Schema):
    """One search result. ``passage`` is the part that matched, if the article is longer than that part."""

    evidence: Evidence
    passage: str | None = None


class Currency(StrEnum):
    IN_FORCE = "in_force"
    NOT_IN_FORCE = "not_in_force"
    UNCONFIRMED = "unconfirmed"


class CurrencyReason(StrEnum):
    """Why a text counts as in force, or not. The page says it in the reader's language."""

    CONFIRMED = "confirmed"
    EDITION_TOO_NEW = "edition_too_new"
    START_UNKNOWN = "start_unknown"
    NOT_STARTED = "not_started"
    STATUS_UNKNOWN = "status_unknown"
    ENDED = "ended"
    LATER_EDITION = "later_edition"
    SOURCE_CHANGED = "source_changed"
    TWO_WORDINGS = "two_wordings"
    APPLIES_LATER = "applies_later"
    CONDITION = "condition"
    CHANGE_MISSING = "change_missing"
    NOT_CHECKED = "not_checked"


_IN_ENGLISH: Mapping[CurrencyReason, str] = {
    CurrencyReason.CONFIRMED: "Edition of {day}, status checked against the source.",
    CurrencyReason.EDITION_TOO_NEW: "This edition ({day}) is later than the date of the request.",
    CurrencyReason.START_UNKNOWN: "It is not established when the act started to apply.",
    CurrencyReason.NOT_STARTED: "The act applies only from {day}.",
    CurrencyReason.STATUS_UNKNOWN: "The source gives no status that we recognise.",
    CurrencyReason.ENDED: "The act is no longer in force ({day}).",
    CurrencyReason.LATER_EDITION: "A later edition exists ({day}).",
    CurrencyReason.SOURCE_CHANGED: "The source has changed its text, and we could not take that over. "
    "Our edition is of {day}.",
    CurrencyReason.TWO_WORDINGS: "For one date the source has two texts of this article that do not agree, "
    "in two records or in two languages.",
    CurrencyReason.APPLIES_LATER: "This wording applies only from {day}.",
    CurrencyReason.CONDITION: "The source attaches a condition: {note}",
    CurrencyReason.CHANGE_MISSING: "A change in force since {day} is missing here.",
    CurrencyReason.NOT_CHECKED: "The source was last checked on {day}.",
}


class CurrencyCheck(Schema):
    currency: Currency
    why: CurrencyReason
    day: date | None = None  # the date that the reason is about
    note: str | None = None  # the publisher's words, if the reason is a condition

    @property
    def reason(self) -> str:
        """In English, for the agents."""
        return _IN_ENGLISH[self.why].format(day=self.day or "date unknown", note=self.note)


DEFAULT_MAX_STATUS_AGE = timedelta(days=7)


def check_currency(
    evidence: Evidence, as_of: date, max_status_age: timedelta = DEFAULT_MAX_STATUS_AGE
) -> CurrencyCheck:
    """Was this text in force on ``as_of``, as far as our copy of the source can tell?

    "In force" here means what the publisher records. Whether a provision applies to a particular
    case is a legal question that this function does not answer.
    """
    edition_date = evidence.edition.edition_date

    def doubt(why: CurrencyReason, day: date | None = None, note: str | None = None) -> CurrencyCheck:
        return CurrencyCheck(currency=Currency.UNCONFIRMED, why=why, day=day, note=note)

    def not_in_force(why: CurrencyReason, day: date | None) -> CurrencyCheck:
        return CurrencyCheck(currency=Currency.NOT_IN_FORCE, why=why, day=day)

    if edition_date > as_of:
        return doubt(CurrencyReason.EDITION_TOO_NEW, edition_date)
    if evidence.effective_date is None:
        return doubt(CurrencyReason.START_UNKNOWN)
    if as_of < evidence.effective_date:
        return not_in_force(CurrencyReason.NOT_STARTED, evidence.effective_date)
    if evidence.status is ActStatus.UNKNOWN:
        return doubt(CurrencyReason.STATUS_UNKNOWN)
    if evidence.status in (ActStatus.REPEALED, ActStatus.TERMINATED):
        ended = evidence.out_of_force_since
        if ended is None or as_of >= ended:
            return not_in_force(CurrencyReason.ENDED, ended)
    later = evidence.next_edition_date
    if later is not None and later <= as_of:
        is_ours = later == edition_date  # the import refused what the source shows for this date now
        return doubt(CurrencyReason.SOURCE_CHANGED if is_ours else CurrencyReason.LATER_EDITION, later)
    if evidence.conflicting_record:
        return doubt(CurrencyReason.TWO_WORDINGS)
    for notice in evidence.notices:
        if notice.only_information:
            continue
        if notice.applies_from is not None:
            if as_of < notice.applies_from:
                return doubt(CurrencyReason.APPLIES_LATER, notice.applies_from)
            continue
        if notice.effective_from is None:
            return doubt(CurrencyReason.CONDITION, note=notice.text)
        if edition_date < notice.effective_from <= as_of:
            return doubt(CurrencyReason.CHANGE_MISSING, notice.effective_from)
    checked = evidence.status_checked_at.date()
    if as_of - checked > max_status_age:
        return doubt(CurrencyReason.NOT_CHECKED, checked)
    return CurrencyCheck(currency=Currency.IN_FORCE, why=CurrencyReason.CONFIRMED, day=edition_date)


class Citation(Schema):
    """A claim's pointer to evidence: which article, and the exact words relied on."""

    evidence_id: NonEmpty
    quote: Annotated[str, StringConstraints(strip_whitespace=True, min_length=12)]


class CitationProblem(StrEnum):
    UNKNOWN_EVIDENCE = "unknown_evidence"
    QUOTE_NOT_FOUND = "quote_not_found"
    UNOFFICIAL_LANGUAGE = "unofficial_language"
    NOT_IN_FORCE = "not_in_force"
    CURRENCY_UNCONFIRMED = "currency_unconfirmed"


class CitationCheck(Schema):
    citation: Citation
    problems: tuple[CitationProblem, ...] = ()


_QUOTES = dict.fromkeys(map(ord, "«»“”„‟″"), '"')
_DASHES = dict.fromkeys(map(ord, "‐‑‒–—―−"), "-")
# The source writes some Latin letters inside Cyrillic words. Nobody can see it, so nobody can quote it.
_LOOKALIKES = str.maketrans("ABCEHIKMOPTXYaceiopxy", "АВСЕНІКМОРТХУасеіорху")


def comparable(text: str) -> str:
    """Remove differences that a reader cannot see. Wording, digits and case stay as they are."""
    folded = unicodedata.normalize("NFC", text).translate(_QUOTES | _DASHES | _LOOKALIKES)
    return re.sub(r"\s+", " ", folded).strip()


def check_citation(
    citation: Citation,
    evidence: Mapping[str, Evidence],
    as_of: date,
    max_status_age: timedelta = DEFAULT_MAX_STATUS_AGE,
) -> CitationCheck:
    """The part of citation checking that needs no model. ``evidence`` is what this task retrieved."""
    source = evidence.get(citation.evidence_id)
    if source is None:
        return CitationCheck(citation=citation, problems=(CitationProblem.UNKNOWN_EVIDENCE,))

    problems: list[CitationProblem] = []
    if comparable(citation.quote) not in comparable(source.text):
        problems.append(CitationProblem.QUOTE_NOT_FOUND)
    if not source.edition.language.quotable:
        problems.append(CitationProblem.UNOFFICIAL_LANGUAGE)
    currency = check_currency(source, as_of, max_status_age).currency
    if currency is Currency.NOT_IN_FORCE:
        problems.append(CitationProblem.NOT_IN_FORCE)
    elif currency is Currency.UNCONFIRMED:
        problems.append(CitationProblem.CURRENCY_UNCONFIRMED)
    return CitationCheck(citation=citation, problems=tuple(problems))
