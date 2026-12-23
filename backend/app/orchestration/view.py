"""What a reader gets: the report together with everything that stands behind it.

The report itself holds texts and IDs. Here the IDs become quotes, article numbers, links, dates and labels.
All of them come from stored records and none from a model. The web page and the Markdown file show the same
view.
"""

from collections.abc import Iterable, Mapping, Sequence
from datetime import date

from pydantic import AwareDatetime, HttpUrl, PositiveInt

from app.orchestration import labels
from app.orchestration.labels import Doubt
from app.schemas.base import ArticleNumber, Language, NonEmpty, Schema
from app.schemas.claims import Claim, ClaimKind, ClaimVerification, StatementStatus, Support, is_current
from app.schemas.contract import Clause, Confidence, FindingKind, Obligation, RiskLevel
from app.schemas.legal import CitationProblem, Currency, Evidence, check_currency
from app.schemas.report import Report, ReportBasis, ReportBlock, ReportSection, SectionKind
from app.schemas.state import TaskState


class SourceView(Schema):
    """An article that the report uses. ``number`` is its place in the list of sources."""

    number: PositiveInt
    evidence_id: NonEmpty
    act: NonEmpty
    article: ArticleNumber
    title: str
    headings: tuple[str, ...]
    language: Language
    text: NonEmpty
    url: HttpUrl
    edition_date: date
    currency: Currency
    currency_note: NonEmpty  # why, in the language of the report
    changed: bool  # it reads differently today, or is gone


class QuoteView(Schema):
    source: PositiveInt
    text: NonEmpty


class StatementView(Schema):
    """A claim that the report rests on, with its label and its quotes."""

    claim_id: NonEmpty
    kind: ClaimKind
    status: StatementStatus
    label: NonEmpty
    text: NonEmpty
    doubts: tuple[NonEmpty, ...]
    checker_note: str | None  # the Fact Checker's own words, if it agreed only in part
    quotes: tuple[QuoteView, ...]
    builds_on: tuple[NonEmpty, ...]


class RiskView(Schema):
    level: RiskLevel
    label: NonEmpty
    confidence: Confidence
    confidence_label: NonEmpty
    confidence_reason: NonEmpty
    consequence: NonEmpty
    lawyer_question: str | None


class FindingView(Schema):
    finding_id: NonEmpty
    kind: FindingKind
    kind_label: NonEmpty
    status: StatementStatus
    label: NonEmpty
    title: NonEmpty
    explanation: NonEmpty
    clauses: tuple[NonEmpty, ...]  # names of the clauses
    clause_ids: tuple[NonEmpty, ...]
    claim_ids: tuple[NonEmpty, ...]
    risk: RiskView | None


class ClauseView(Schema):
    """A clause of the contract with everything that was found out about it."""

    clause_id: NonEmpty
    name: NonEmpty  # the number as printed in the contract, or the place in it
    heading: str | None
    text: NonEmpty
    page: PositiveInt | None
    reviewed: bool
    summary: str | None
    obligations: tuple[Obligation, ...]
    finding_ids: tuple[NonEmpty, ...]
    sources: tuple[PositiveInt, ...]  # articles that the search found for this clause


class BlockView(Schema):
    text: NonEmpty
    status: StatementStatus | None  # of the weakest statement behind it
    label: str | None
    sources: tuple[PositiveInt, ...]
    claim_ids: tuple[NonEmpty, ...]
    finding_ids: tuple[NonEmpty, ...]


class SectionView(Schema):
    kind: SectionKind
    title: NonEmpty
    blocks: tuple[BlockView, ...]


class ReportView(Schema):
    report_id: NonEmpty
    task_id: NonEmpty
    question: NonEmpty
    language: Language
    as_of: date
    created_at: AwareDatetime
    ai_generated: bool
    sections: tuple[SectionView, ...]
    statements: tuple[StatementView, ...]
    findings: tuple[FindingView, ...]
    clauses: tuple[ClauseView, ...]
    sources: tuple[SourceView, ...]
    limitations: tuple[NonEmpty, ...]
    counts: Mapping[StatementStatus, int]  # of all statements of the task, the rejected ones included


_WEAKEST_FIRST = (
    StatementStatus.UNCONFIRMED,
    StatementStatus.MISSING_INFORMATION,
    StatementStatus.ASSUMPTION,
    StatementStatus.INTERPRETATION,
    StatementStatus.VERIFIED_FACT,
)


def view_of(report_id: str, report: Report, state: TaskState, clauses: Sequence[Clause] = ()) -> ReportView:
    basis = ReportBasis.of(state)
    language = report.language
    blocks = [block for section in report.sections for block in section.blocks]
    claim_ids = _claims_behind(blocks, state, basis)
    numbers = _numbers_of_sources(blocks, claim_ids, state)
    findings = dict.fromkeys(key for block in blocks for key in block.finding_ids)
    printed = {clause.clause_id: labels.clause_name(clause, language) for clause in clauses}
    changed = {item.evidence_id for item in report.changed}
    sections = [
        SectionView(
            kind=section.kind,
            title=labels.SECTIONS[section.kind][language],
            blocks=tuple(
                _block(block, state, basis, numbers, language)
                for block in section.blocks
                if not block.clause_ids or not clauses  # else the clause itself lists its articles
            ),
        )
        for section in report.sections
    ]
    return ReportView(
        report_id=report_id,
        task_id=report.task_id,
        question=state.request.text,
        language=language,
        as_of=report.as_of,
        created_at=report.created_at,
        ai_generated=report.ai_generated,
        sections=tuple(section for section in sections if section.blocks),
        statements=tuple(_statement(key, state, basis, numbers, language) for key in claim_ids),
        findings=tuple(_finding(key, state, basis, printed, language) for key in findings),
        clauses=tuple(
            _clause(clause, printed[clause.clause_id], blocks, state, findings, numbers) for clause in clauses
        ),
        sources=tuple(
            _source(number, state.evidence[key], report.as_of, language, key in changed)
            for key, number in numbers.items()
        ),
        limitations=report.limitations,
        counts=count_statuses(basis),
    )


def _claims_behind(blocks: Iterable[ReportBlock], state: TaskState, basis: ReportBasis) -> list[str]:
    """The claims named in the report and those that they build on, in the order of the report."""
    found: dict[str, None] = {}

    def add(claim_id: str) -> None:
        if claim_id not in found:
            found[claim_id] = None
            for parent in state.claims[claim_id].depends_on:
                add(parent)

    for block in blocks:
        for claim_id in block.claim_ids:
            add(claim_id)
        for finding_id in block.finding_ids:
            for claim_id in basis.claims_of[finding_id]:
                add(claim_id)
    return list(found)


def evidence_behind(sections: Iterable[ReportSection], state: TaskState) -> list[str]:
    """The articles that a report uses, in the order in which it lists them."""
    blocks = [block for section in sections for block in section.blocks]
    return list(_numbers_of_sources(blocks, _claims_behind(blocks, state, ReportBasis.of(state)), state))


def _clause(
    clause: Clause,
    name: str,
    blocks: Iterable[ReportBlock],
    state: TaskState,
    shown: Mapping[str, None],
    numbers: Mapping[str, int],
) -> ClauseView:
    review = state.clause_reviews.get(clause.clause_id)
    found = [key for block in blocks if clause.clause_id in block.clause_ids for key in block.evidence_ids]
    return ClauseView(
        clause_id=clause.clause_id,
        name=name,
        heading=clause.heading,
        text=clause.text,
        page=clause.page,
        reviewed=review is not None,
        summary=review.summary if review else None,
        obligations=review.obligations if review else (),
        finding_ids=tuple(key for key in shown if clause.clause_id in state.findings[key].clause_ids),
        sources=tuple(numbers[key] for key in found if key in numbers),
    )


def _numbers_of_sources(
    blocks: Iterable[ReportBlock], claim_ids: Iterable[str], state: TaskState
) -> dict[str, int]:
    listed = [key for block in blocks for key in block.evidence_ids]
    cited = [item.evidence_id for claim_id in claim_ids for item in state.claims[claim_id].citations]
    known = [key for key in dict.fromkeys([*listed, *cited]) if key in state.evidence]
    return {key: number for number, key in enumerate(known, start=1)}


def _block(
    block: ReportBlock, state: TaskState, basis: ReportBasis, numbers: Mapping[str, int], language: Language
) -> BlockView:
    behind = [*block.claim_ids, *(key for item in block.finding_ids for key in basis.claims_of[item])]
    used = [
        *block.evidence_ids,
        *(item.evidence_id for claim_id in behind for item in state.claims[claim_id].citations),
    ]
    statuses = {basis.claims[key] for key in block.claim_ids}
    statuses |= {basis.findings[key] for key in block.finding_ids}
    status = next((item for item in _WEAKEST_FIRST if item in statuses), None)
    return BlockView(
        text=block.text,
        status=status,
        label=labels.STATUSES[status][language] if status else None,
        sources=tuple(dict.fromkeys(numbers[key] for key in used if key in numbers)),
        claim_ids=block.claim_ids,
        finding_ids=block.finding_ids,
    )


def _source(number: int, evidence: Evidence, as_of: date, language: Language, changed: bool) -> SourceView:
    check = check_currency(evidence, as_of)
    return SourceView(
        number=number,
        evidence_id=evidence.evidence_id,
        act=evidence.act_title,
        article=evidence.article,
        title=evidence.article_title,
        headings=evidence.headings,
        language=evidence.edition.language,
        text=evidence.text,
        url=evidence.source_url,
        edition_date=evidence.edition.edition_date,
        currency=check.currency,
        currency_note=labels.about_currency(check, language),
        changed=changed,
    )


def _statement(
    claim_id: str, state: TaskState, basis: ReportBasis, numbers: Mapping[str, int], language: Language
) -> StatementView:
    claim, status = state.claims[claim_id], basis.claims[claim_id]
    verdict = state.verifications.get(claim_id)
    if verdict is not None and not is_current(claim, verdict, state.claims):
        verdict = None
    doubts = _doubts(claim, verdict) if status is StatementStatus.UNCONFIRMED else []
    return StatementView(
        claim_id=claim_id,
        kind=claim.kind,
        status=status,
        label=labels.STATUSES[status][language],
        text=claim.text,
        doubts=tuple(labels.DOUBTS[item][language] for item in doubts),
        checker_note=verdict.reason if verdict and Doubt.PARTIAL_SUPPORT in doubts else None,
        quotes=tuple(
            QuoteView(source=numbers[item.evidence_id], text=item.quote)
            for item in claim.citations
            if item.evidence_id in numbers
        ),
        builds_on=claim.depends_on,
    )


_CITATION_DOUBTS = {
    CitationProblem.NOT_IN_FORCE: Doubt.NOT_IN_FORCE,
    CitationProblem.CURRENCY_UNCONFIRMED: Doubt.CURRENCY_UNCONFIRMED,
    CitationProblem.UNOFFICIAL_LANGUAGE: Doubt.UNOFFICIAL_LANGUAGE,
}


def _doubts(claim: Claim, verdict: ClaimVerification | None) -> list[Doubt]:
    if claim.kind not in (ClaimKind.LEGAL_RULE, ClaimKind.INTERPRETATION):
        return [Doubt.BUILDS_ON_DOUBT]
    if verdict is None:
        return [Doubt.NOT_CHECKED]
    found = [
        _CITATION_DOUBTS[problem]
        for check in verdict.citation_checks
        for problem in check.problems
        if problem in _CITATION_DOUBTS
    ]
    if verdict.support is None:
        found.append(Doubt.CHECK_UNFINISHED)
    elif verdict.support is Support.PARTIAL:
        found.append(Doubt.PARTIAL_SUPPORT)
    if verdict.conflicts_with:
        found.append(Doubt.CONFLICT)
    return list(dict.fromkeys(found)) or [Doubt.BUILDS_ON_DOUBT]


def _finding(
    finding_id: str, state: TaskState, basis: ReportBasis, printed: Mapping[str, str], language: Language
) -> FindingView:
    finding, status = state.findings[finding_id], basis.findings[finding_id]
    risk = state.risks.get(finding_id)
    return FindingView(
        finding_id=finding_id,
        kind=finding.kind,
        kind_label=labels.FINDINGS[finding.kind][language],
        status=status,
        label=labels.STATUSES[status][language],
        title=finding.title,
        explanation=finding.explanation,
        clauses=tuple(printed.get(key, key) for key in finding.clause_ids),
        clause_ids=finding.clause_ids,
        claim_ids=finding.claim_ids,
        risk=RiskView(
            level=risk.level,
            label=labels.RISKS[risk.level][language],
            confidence=risk.confidence,
            confidence_label=labels.CONFIDENCE[risk.confidence][language],
            confidence_reason=risk.confidence_reason,
            consequence=risk.consequence,
            lawyer_question=risk.lawyer_question,
        )
        if risk
        else None,
    )


def count_statuses(basis: ReportBasis) -> dict[StatementStatus, int]:
    found = dict.fromkeys(StatementStatus, 0)
    for status in basis.claims.values():
        found[status] += 1
    return found
