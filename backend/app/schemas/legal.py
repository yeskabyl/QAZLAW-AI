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
    """

    text: NonEmpty
    effective_from: date | None = None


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
    conflicting_record: bool = False  # the source holds another wording of this article for the same date


class SearchHit(Schema):
    """One search result. ``passage`` is the part that matched, if the article is longer than that part."""

    evidence: Evidence
    passage: str | None = None


class Currency(StrEnum):
    IN_FORCE = "in_force"
    NOT_IN_FORCE = "not_in_force"
    UNCONFIRMED = "unconfirmed"


class CurrencyCheck(Schema):
    currency: Currency
    reason: NonEmpty


DEFAULT_MAX_STATUS_AGE = timedelta(days=7)


def check_currency(
    evidence: Evidence, as_of: date, max_status_age: timedelta = DEFAULT_MAX_STATUS_AGE
) -> CurrencyCheck:
    """Was this text in force on ``as_of``, as far as our copy of the source can tell?

    "In force" here means what the publisher records. Whether a provision applies to a particular
    case is a legal question that this function does not answer.
    """
    edition_date = evidence.edition.edition_date

    def result(currency: Currency, reason: str) -> CurrencyCheck:
        return CurrencyCheck(currency=currency, reason=reason)

    if edition_date > as_of:
        return result(Currency.UNCONFIRMED, f"This edition ({edition_date}) is later than {as_of}.")
    if evidence.effective_date is None:
        return result(Currency.UNCONFIRMED, "It is not established when the act started to apply.")
    if as_of < evidence.effective_date:
        return result(Currency.NOT_IN_FORCE, f"The act applies only from {evidence.effective_date}.")
    if evidence.status is ActStatus.UNKNOWN:
        return result(Currency.UNCONFIRMED, "The source gives no status that we recognise.")
    if evidence.status in (ActStatus.REPEALED, ActStatus.TERMINATED):
        ended = evidence.out_of_force_since
        if ended is None or as_of >= ended:
            return result(
                Currency.NOT_IN_FORCE, f"The act is no longer in force ({ended or 'date unknown'})."
            )
    if evidence.next_edition_date is not None and evidence.next_edition_date <= as_of:
        return result(Currency.UNCONFIRMED, f"A later edition exists ({evidence.next_edition_date}).")
    if evidence.conflicting_record:
        return result(Currency.UNCONFIRMED, "The source holds two wordings of this article for one date.")
    for notice in evidence.notices:
        if notice.effective_from is None:
            return result(Currency.UNCONFIRMED, f"The source attaches a condition: {notice.text}")
        if edition_date < notice.effective_from <= as_of:
            return result(
                Currency.UNCONFIRMED, f"A change in force since {notice.effective_from} is missing here."
            )
    if as_of - evidence.status_checked_at.date() > max_status_age:
        return result(
            Currency.UNCONFIRMED, f"The source was last checked on {evidence.status_checked_at.date()}."
        )
    return result(Currency.IN_FORCE, f"Edition of {edition_date}, status checked against the source.")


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


def _comparable(text: str) -> str:
    """Remove differences of typography and spacing. Wording, digits and case stay as they are."""
    folded = unicodedata.normalize("NFC", text).translate(_QUOTES | _DASHES)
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
    if _comparable(citation.quote) not in _comparable(source.text):
        problems.append(CitationProblem.QUOTE_NOT_FOUND)
    if not source.edition.language.quotable:
        problems.append(CitationProblem.UNOFFICIAL_LANGUAGE)
    currency = check_currency(source, as_of, max_status_age).currency
    if currency is Currency.NOT_IN_FORCE:
        problems.append(CitationProblem.NOT_IN_FORCE)
    elif currency is Currency.UNCONFIRMED:
        problems.append(CitationProblem.CURRENCY_UNCONFIRMED)
    return CitationCheck(citation=citation, problems=tuple(problems))
