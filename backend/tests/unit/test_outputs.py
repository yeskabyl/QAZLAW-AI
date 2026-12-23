"""Contract findings, risks, approvals and the final report."""

from dataclasses import replace
from datetime import timedelta

import pytest
from pydantic import ValidationError

from app.schemas.approval import ApprovalDecision, ApprovalKind, ApprovalRequest, permits
from app.schemas.base import AgentId, Language
from app.schemas.claims import StatementStatus
from app.schemas.contract import Confidence, Finding, FindingKind, RiskAssessment, RiskLevel
from app.schemas.report import (
    Report,
    ReportBasis,
    ReportBlock,
    ReportSection,
    SectionKind,
    mentioned_articles,
    report_problems,
)
from tests.unit.builders import NOW, TODAY


def finding(kind: FindingKind, clause_ids: tuple[str, ...] = (), claim_ids: tuple[str, ...] = ()) -> Finding:
    return Finding(
        finding_id="f1",
        author=AgentId.COMPLIANCE,
        kind=kind,
        title="Test",
        explanation="Test",
        clause_ids=clause_ids,
        claim_ids=claim_ids,
    )


def test_every_finding_names_its_clause_and_its_legal_basis() -> None:
    finding(FindingKind.AMBIGUOUS, clause_ids=("4.2",))
    finding(FindingKind.CONFLICT_WITH_LAW, clause_ids=("4.2",), claim_ids=("c1",))
    finding(FindingKind.MISSING_PROVISION, claim_ids=("c1",))
    for kind, clauses, claims in [
        (FindingKind.AMBIGUOUS, (), ()),
        (FindingKind.CONFLICT_WITH_LAW, ("4.2",), ()),
        (FindingKind.MISSING_PROVISION, (), ()),
    ]:
        with pytest.raises(ValidationError):
            finding(kind, clauses, claims)


@pytest.mark.parametrize("link", ["https://evil.example/pay", "HTTP://evil.example", "www.evil.example"])
def test_a_report_cannot_send_the_reader_to_a_link_that_we_did_not_add(link: str) -> None:
    basis = ReportBasis({"c1": StatementStatus.VERIFIED_FACT}, {}, {}, {"c1": frozenset()}, has_doubts=False)
    block = ReportBlock(text=f"Подробнее: {link}", claim_ids=("c1",))
    [problem] = report_problems([ReportSection(kind=SectionKind.ANSWER, blocks=(block,))], basis)
    assert "link" in problem


def risk(level: RiskLevel, confidence: Confidence, lawyer_question: str | None = None) -> RiskAssessment:
    return RiskAssessment(
        finding_id="f1",
        level=level,
        confidence=confidence,
        confidence_reason="Test",
        consequence="Test",
        lawyer_question=lawyer_question,
    )


@pytest.mark.parametrize(
    ("level", "confidence"),
    [
        (RiskLevel.CRITICAL, Confidence.HIGH),
        (RiskLevel.HIGH, Confidence.HIGH),
        (RiskLevel.LOW, Confidence.LOW),
    ],
)
def test_serious_or_uncertain_risks_go_to_a_lawyer(level: RiskLevel, confidence: Confidence) -> None:
    with pytest.raises(ValidationError, match="lawyer"):
        risk(level, confidence)
    assert risk(level, confidence, "Is this clause void?").lawyer_question


def test_a_minor_and_certain_risk_needs_no_lawyer() -> None:
    assert risk(RiskLevel.MEDIUM, Confidence.HIGH).lawyer_question is None


def test_an_approval_covers_one_payload_for_a_limited_time() -> None:
    request = ApprovalRequest(
        approval_id="a1",
        kind=ApprovalKind.SEND_DOCUMENT,
        summary="Send the masked text",
        recipient="Anthropic",
        payload_sha256="b" * 64,
        requested_at=NOW,
        expires_at=NOW + timedelta(hours=1),
    )
    yes = ApprovalDecision(approval_id="a1", approved=True, decided_by="user-1", decided_at=NOW)
    no = yes.model_copy(update={"approved": False})
    other = yes.model_copy(update={"approval_id": "a2"})

    assert permits(request, yes, "b" * 64, NOW)
    assert not permits(request, None, "b" * 64, NOW)
    assert not permits(request, no, "b" * 64, NOW)
    assert not permits(request, other, "b" * 64, NOW)
    assert not permits(request, yes, "c" * 64, NOW)
    assert not permits(request, yes, "b" * 64, NOW + timedelta(hours=1))


def test_sending_data_out_requires_a_named_recipient() -> None:
    with pytest.raises(ValidationError, match="who receives it"):
        ApprovalRequest(
            approval_id="a1",
            kind=ApprovalKind.EXTERNAL_ACTION,
            summary="Send",
            payload_sha256="b" * 64,
            requested_at=NOW,
            expires_at=NOW,
        )


BASIS = ReportBasis(
    claims={
        "good": StatementStatus.VERIFIED_FACT,
        "bad": StatementStatus.REJECTED,
        "other": StatementStatus.VERIFIED_FACT,
    },
    findings={"f1": StatementStatus.INTERPRETATION, "f2": StatementStatus.REJECTED},
    claims_of={"f1": ("good",), "f2": ("bad",)},
    articles={"good": frozenset({"36", "36-1"}), "bad": frozenset({"40"}), "other": frozenset({"7"})},
    has_doubts=False,
)


def problems(
    text: str = "Yes.",
    kind: SectionKind = SectionKind.ANSWER,
    basis: ReportBasis = BASIS,
    **rests_on: tuple[str, ...],
) -> list[str]:
    sections = [ReportSection(kind=kind, blocks=(ReportBlock.model_validate({"text": text, **rests_on}),))]
    if kind is not SectionKind.ANSWER:
        answer = ReportBlock(text="Yes.", claim_ids=("good",))
        sections.append(ReportSection(kind=SectionKind.ANSWER, blocks=(answer,)))
    return report_problems(sections, basis)


def test_a_report_may_use_only_what_survived_checking() -> None:
    assert problems(claim_ids=("good",)) == []
    assert problems(finding_ids=("f1",), kind=SectionKind.RISKS) == []
    assert problems(claim_ids=("bad", "ghost")) == [
        "answer, block 1: uses rejected claim bad",
        "answer, block 1: unknown claim ghost",
    ]
    assert problems(finding_ids=("f2", "f9"), kind=SectionKind.RISKS) == [
        "risks, block 1: uses rejected finding f2",
        "risks, block 1: unknown finding f9",
    ]


def test_a_report_cannot_state_law_without_a_claim() -> None:
    assert problems("It is always legal.") == ["answer, block 1: rests on no claim"]
    assert problems("Ask about the notice period.", kind=SectionKind.LAWYER_REVIEW) == []


def test_a_report_must_answer_and_must_not_hide_doubt() -> None:
    assert report_problems([], BASIS) == ["the report has no answer"]
    doubtful = replace(BASIS, has_doubts=True)
    assert problems(claim_ids=("good",), basis=doubtful) == [
        "something is unconfirmed or missing, and the report has no section about it"
    ]
    assert problems(kind=SectionKind.LIMITATIONS, basis=doubtful) == []


def test_a_report_mentions_only_articles_that_its_claims_cite() -> None:
    assert problems("По ст. 36 срок короче, см. также статью 36-1.", claim_ids=("good",)) == []
    assert problems("Статья 7 говорит иначе.", claim_ids=("good",)) == [
        "answer, block 1: mentions article 7, which none of its claims cites"
    ]
    assert problems("Статья 7 говорит иначе.", claim_ids=("good", "other")) == []
    assert problems("36-бап және 40-баптың талабы.", finding_ids=("f1",), kind=SectionKind.RISKS) == [
        "risks, block 1: mentions article 40, which none of its claims cites"
    ]
    assert problems("See article 99.", kind=SectionKind.LAWYER_REVIEW) == [
        "lawyer_review, block 1: mentions article 99, which none of its claims cites"
    ]


@pytest.mark.parametrize(
    ("text", "numbers"),
    [
        ("в ст.36 и ст. 36-1", {"36", "36-1"}),
        ("Статьями 36, 37 и 40 установлено", {"36", "37", "40"}),
        ("статей 26–28", {"26", "28"}),
        ("подпункт 3) пункта 1 статьи 52", {"52"}),
        ("36-бабының 2-тармағы", {"36"}),
        ("36 және 37-1-баптар", {"36", "37-1"}),
        ("Articles 36 and 37-1, Art. 5", {"36", "37-1", "5"}),
        ("пункт 4.2 договора, 30 дней, статус 5, часть 3", set()),
        ("the first part 7, a start 12, 5 баға", set()),
    ],
)
def test_article_numbers_are_found_in_three_languages(text: str, numbers: set[str]) -> None:
    assert mentioned_articles(text) == numbers


def test_every_report_names_the_limits_of_the_service() -> None:
    values: dict[str, object] = {
        "task_id": "t1",
        "language": Language.RU,
        "as_of": TODAY,
        "created_at": NOW,
        "author": "writer",
        "sections": (),
        "limitations": ("Court practice was not searched.",),
    }
    assert Report.model_validate(values).ai_generated
    with pytest.raises(ValidationError):
        Report.model_validate(values | {"limitations": ()})
