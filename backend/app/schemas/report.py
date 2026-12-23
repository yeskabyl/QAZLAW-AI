"""The report a user receives, and the last check before it is shown.

The writer arranges and explains claims. It does not add law: every block names what it rests on, and
article numbers, quotes and links are filled in from stored evidence instead of the writer's text.
"""

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from enum import StrEnum
from typing import Annotated, Literal

from pydantic import AwareDatetime, Field

from app.schemas.base import Language, NonEmpty, Schema
from app.schemas.claims import ClaimKind, StatementStatus, classify
from app.schemas.contract import finding_status
from app.schemas.legal import Evidence
from app.schemas.state import TaskState


class SectionKind(StrEnum):
    NOTICE = "notice"  # a fixed text from code, for example why there is no analysis
    ANSWER = "answer"
    REMARKS = "remarks"  # what code noticed: references that lead nowhere, blanks, commands to a program
    APPLICABLE_LAW = "applicable_law"
    ANALYSIS = "analysis"
    RISKS = "risks"
    SOURCES = "sources"  # articles that the search found, without any analysis
    LIMITATIONS = "limitations"
    LAWYER_REVIEW = "lawyer_review"


# Sections that say something about the law, so every block in them must rest on a claim or a finding.
_LEGAL = {SectionKind.ANSWER, SectionKind.APPLICABLE_LAW, SectionKind.ANALYSIS, SectionKind.RISKS}


class ReportBlock(Schema):
    text: NonEmpty
    claim_ids: tuple[NonEmpty, ...] = ()
    finding_ids: tuple[NonEmpty, ...] = ()
    evidence_ids: tuple[NonEmpty, ...] = ()  # only in the list of sources, which code writes
    clause_ids: tuple[NonEmpty, ...] = ()  # the clause that these articles were found for


class ReportSection(Schema):
    kind: SectionKind
    blocks: tuple[ReportBlock, ...]


class ChangedArticle(Schema):
    """An article of the report that reads differently today, or is gone."""

    evidence_id: NonEmpty
    edition_date: date | None  # of the text that applies today; none if the article is gone


class Report(Schema):
    task_id: NonEmpty
    language: Language
    as_of: date
    created_at: AwareDatetime
    author: Literal["writer", "code"]  # code: a plain version, used if there is no acceptable text
    sections: tuple[ReportSection, ...]
    limitations: Annotated[tuple[NonEmpty, ...], Field(min_length=1)]  # added by code to every report
    changed: tuple[ChangedArticle, ...] = ()
    ai_generated: bool = True  # machine-readable mark; the visible notice is added when it is shown


# --- The final gate ----------------------------------------------------------------------------------


@dataclass(frozen=True)
class ReportBasis:
    """What a report may rest on."""

    claims: Mapping[str, StatementStatus]
    findings: Mapping[str, StatementStatus]
    claims_of: Mapping[str, tuple[str, ...]]  # finding ID -> the claims behind it
    articles: Mapping[str, frozenset[str]]  # claim ID -> numbers of the articles behind it
    has_doubts: bool  # something is unconfirmed or missing, so the report has to say so

    @classmethod
    def of(cls, state: TaskState) -> "ReportBasis":
        claims = classify(state.claims.values(), state.verifications)
        findings = {key: finding_status(item, claims) for key, item in state.findings.items()}
        shown = [*claims.values(), *findings.values()]
        return cls(
            claims=claims,
            findings=findings,
            claims_of={key: item.claim_ids for key, item in state.findings.items()},
            articles={
                key: frozenset(item.article for item in evidence_of([key], state)) for key in state.claims
            },
            has_doubts=StatementStatus.UNCONFIRMED in shown
            or any(claim.kind is ClaimKind.MISSING_INFORMATION for claim in state.claims.values())
            or any(issue.open_points for issue in state.issues.values()),
        )


def evidence_of(claim_ids: Iterable[str], state: TaskState) -> list[Evidence]:
    """The articles that these claims rest on, directly or through other claims."""
    waiting, seen = list(claim_ids), dict[str, None]()
    for claim_id in waiting:
        if claim_id not in seen:
            seen[claim_id] = None
            waiting += state.claims[claim_id].depends_on
    cited = dict.fromkeys(item.evidence_id for key in seen for item in state.claims[key].citations)
    return [state.evidence[key] for key in cited if key in state.evidence]


# All of these read untrusted text, so none may try the same characters again and again.
_LINK = re.compile(r"(?:\w{1,20}://|\bwww\.)\S*", re.IGNORECASE)
_NUMBER = r"\d+(?:-\d+)*"
_LIST = rf"{_NUMBER}(?:\s*(?:,|и|или|по|және|мен|немесе|and|or|to|–|—)\s*{_NUMBER})*"
_MENTIONS = (
    re.compile(rf"\bст(?:\.|атьи|атья|атье|атью|атьей|атьёй|атей|атьям|атьях|атьями)\s*({_LIST})", re.I),
    # Kazakh puts the number first: 36-бап, 36-бабы. The last group says whether the word follows the list.
    re.compile(rf"(?<!\d)(?<!\d-)({_LIST})(\s*+(?:-\s*+)?ба[пб])?", re.I),
    re.compile(rf"\bart(?:\.|icles?)?\s*({_LIST})", re.I),
)


def mentions(text: str) -> list[tuple[int, int, tuple[str, ...]]]:
    """Where a text names articles: start, end and the numbers, in Russian, Kazakh or English."""
    found = (match for pattern in _MENTIONS for match in pattern.finditer(text) if match.groups()[-1])
    return sorted((item.start(), item.end(), tuple(re.findall(_NUMBER, item[1]))) for item in found)


def mentioned_articles(text: str) -> frozenset[str]:
    return frozenset(number for _, _, numbers in mentions(text) for number in numbers)


def unbacked(text: str, articles: Iterable[str], read: Iterable[str]) -> frozenset[str]:
    """What a text names although its author cannot have it from the sources: articles and links.

    ``articles``: the numbers of the cited articles. ``read``: the texts behind it. The law and a contract
    name other articles themselves, so a text may repeat those.
    """
    sources = tuple(read)
    known = mentioned_articles("\n".join(sources)).union(articles)
    links = {link.rstrip(".,;:!?)»\"'") for link in _LINK.findall(text)}
    links = {link for link in links if not any(link in source for source in sources)}
    return (mentioned_articles(text) - known) | links


def report_problems(sections: Sequence[ReportSection], basis: ReportBasis) -> list[str]:
    """Why this text may not be shown. An empty list means it may."""
    problems: list[str] = []
    for section in sections:
        for number, block in enumerate(section.blocks, start=1):
            where = f"{section.kind}, block {number}"
            problems += [f"{where}: {problem}" for problem in block_problems(section.kind, block, basis)]
    kinds = [section.kind for section in sections]
    if SectionKind.ANSWER not in kinds:
        problems.append("the report has no answer")
    if basis.has_doubts and SectionKind.LIMITATIONS not in kinds:
        problems.append("something is unconfirmed or missing, and the report has no section about it")
    return problems


def block_problems(kind: SectionKind, block: ReportBlock, basis: ReportBasis) -> Iterable[str]:
    if kind in _LEGAL and not (block.claim_ids or block.finding_ids):
        yield "rests on no claim"
    if kind is not SectionKind.SOURCES and _LINK.search(block.text):
        yield "contains a link; code adds the links to the sources"
    for what, ids, known in (
        ("claim", block.claim_ids, basis.claims),
        ("finding", block.finding_ids, basis.findings),
    ):
        for item_id in ids:
            if item_id not in known:
                yield f"unknown {what} {item_id}"
            elif known[item_id] is StatementStatus.REJECTED:
                yield f"uses rejected {what} {item_id}"
    behind = {*block.claim_ids, *(key for item in block.finding_ids for key in basis.claims_of.get(item, ()))}
    allowed = frozenset[str]().union(*(basis.articles.get(key, frozenset()) for key in behind))
    for article in sorted(mentioned_articles(block.text) - allowed):
        yield f"mentions article {article}, which none of its claims cites"
