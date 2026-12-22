"""What a model gets to see: parts of the task, prepared for reading.

A view leaves out internal data such as hashes and URLs. What a model never sees, it cannot repeat wrongly.
"""

from collections.abc import Iterable, Mapping
from datetime import date
from typing import Self

from app.schemas.base import ActId, ArticleNumber, Language, NonEmpty, Schema
from app.schemas.claims import LegalIssue
from app.schemas.contract import Clause
from app.schemas.legal import Currency, Evidence, check_currency

# No article of the acts we cover is longer. If one ever is, it is cut for the model, visibly, and the
# stored evidence stays complete.
MAX_ARTICLE_CHARS = 30_000
# About 40,000 tokens of Russian. The rest is named in the report as not used.
MAX_EVIDENCE_CHARS = 90_000


class ActView(Schema):
    act_id: ActId
    title: NonEmpty


class EvidenceView(Schema):
    """One article. Whether it applied on the date is worked out by code and only reported here."""

    evidence_id: NonEmpty
    act: NonEmpty
    headings: tuple[str, ...] = ()
    article: ArticleNumber
    title: str
    language: Language
    text: NonEmpty
    complete: bool  # false if only a part of the article is shown
    in_force: Currency
    in_force_reason: NonEmpty

    @classmethod
    def of(cls, evidence: Evidence, as_of: date, passage: str | None = None) -> Self:
        text = evidence.text if passage is None else passage
        currency = check_currency(evidence, as_of)
        return cls(
            evidence_id=evidence.evidence_id,
            act=evidence.act_title,
            headings=evidence.headings,
            article=evidence.article,
            title=evidence.article_title,
            language=evidence.edition.language,
            text=text[:MAX_ARTICLE_CHARS],
            complete=passage is None and len(text) <= MAX_ARTICLE_CHARS,
            in_force=currency.currency,
            in_force_reason=currency.reason,
        )


def evidence_views(
    known: Mapping[str, Evidence], wanted: Iterable[str], as_of: date
) -> tuple[tuple[EvidenceView, ...], tuple[str, ...]]:
    """The wanted articles in order, as many as fit, and the IDs of those that did not fit."""
    views: list[EvidenceView] = []
    left_out: list[str] = []
    room = MAX_EVIDENCE_CHARS
    for evidence_id in dict.fromkeys(wanted):
        view = EvidenceView.of(known[evidence_id], as_of)
        if len(view.text) > room:
            left_out.append(evidence_id)
        else:
            room -= len(view.text)
            views.append(view)
    return tuple(views), tuple(left_out)


class IssueView(Schema):
    question: NonEmpty
    context: str
    evidence_ids: tuple[NonEmpty, ...]
    open_points: tuple[NonEmpty, ...]

    @classmethod
    def of(cls, issue: LegalIssue) -> Self:
        return cls(
            question=issue.question,
            context=issue.context,
            evidence_ids=issue.evidence_ids,
            open_points=issue.open_points,
        )


class ClauseView(Schema):
    clause_id: NonEmpty
    number: str | None
    heading: str | None = None
    text: NonEmpty

    @classmethod
    def of(cls, clause: Clause) -> Self:
        return cls(clause_id=clause.clause_id, number=clause.number, heading=clause.heading, text=clause.text)
