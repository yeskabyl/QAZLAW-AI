"""Small valid objects for tests. The legal text is invented and is not Kazakhstan law."""

from datetime import UTC, date, datetime

from app.schemas.base import AgentId, Language
from app.schemas.claims import Claim, ClaimKind, ClaimVerification, Support
from app.schemas.legal import ActStatus, Citation, CitationCheck, CitationProblem, EditionRef, Evidence

TODAY = date(2026, 12, 23)
NOW = datetime(2026, 12, 23, 9, 0, tzinfo=UTC)
TEXT = "1. Срок проверки не превышает 3 (трёх) месяцев – кроме «особых случаев», указанных в пункте 2."
QUOTE = "Срок проверки не превышает 3 (трёх) месяцев"


def evidence(**changes: object) -> Evidence:
    base = Evidence.model_validate(
        {
            "evidence_id": "e1",
            "edition": edition(),
            "act_title": "Invented act for tests",
            "act_type": "Law",
            "act_number": None,
            "adoption_date": None,
            "effective_date": date(2016, 1, 1),
            "article": "36",
            "article_title": "Invented article",
            "text": TEXT,
            "source_url": "https://example.org/invented-act",
            "retrieved_at": NOW,
            "status": ActStatus.IN_FORCE,
            "status_checked_at": NOW,
        }
    )
    return Evidence.model_validate(base.model_dump() | changes)


def edition(on: date = date(2026, 9, 6), language: Language = Language.RU) -> EditionRef:
    return EditionRef(act_id="T0000000001", language=language, edition_date=on, content_sha256="a" * 64)


RULE = "The review period is at most three months."


def rule(
    claim_id: str = "c1", quote: str = QUOTE, evidence_id: str = "e1", revision: int = 1, text: str = RULE
) -> Claim:
    return Claim(
        claim_id=claim_id,
        revision=revision,
        author=AgentId.LEGAL_ANALYST,
        kind=ClaimKind.LEGAL_RULE,
        text=text,
        citations=(Citation(evidence_id=evidence_id, quote=quote),),
    )


def reading(claim_id: str, *depends_on: str) -> Claim:
    return Claim(
        claim_id=claim_id,
        author=AgentId.LEGAL_ANALYST,
        kind=ClaimKind.INTERPRETATION,
        text="The clause exceeds the permitted period.",
        depends_on=depends_on,
    )


def verdict(
    claim: Claim,
    support: Support | None = Support.SUPPORTED,
    problems: tuple[CitationProblem, ...] = (),
    conflicts_with: tuple[str, ...] = (),
    reason: str = "test",
) -> ClaimVerification:
    return ClaimVerification(
        claim_id=claim.claim_id,
        revision=claim.revision,
        citation_checks=tuple(CitationCheck(citation=item, problems=problems) for item in claim.citations),
        support=support,
        conflicts_with=conflicts_with,
        reason=reason,
    )
