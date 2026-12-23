"""Uploaded contracts: parsed clauses, findings about them, and the risk attached to each finding."""

from collections.abc import Mapping
from datetime import date
from enum import StrEnum
from typing import Self

from pydantic import NonNegativeInt, PositiveInt, model_validator

from app.schemas.base import AgentId, Language, NonEmpty, Schema, Sha256
from app.schemas.claims import StatementStatus


class ParseWarning(StrEnum):
    """What a reader of the review has to know about the file."""

    NO_TEXT_LAYER = "no_text_layer"  # a scanned page: its text was not read
    RECOGNISED_TEXT = "recognised_text"  # a machine read the page before us and may have made mistakes
    HIDDEN_TEXT = "hidden_text"  # white, tiny or switched off: a person does not see it, but we read it
    TRACKED_CHANGES = "tracked_changes"  # read as if all of them were accepted
    PARTS_NOT_READ = "parts_not_read"
    NUMBERING_GAP = "numbering_gap"  # clause numbers skip, so a clause may be missing
    NO_NUMBERS = "no_numbers"  # the clauses have no numbers, so we split the text by paragraphs


class Rejection(StrEnum):
    """Why a file cannot be reviewed."""

    WRONG_TYPE = "wrong_type"
    OLD_OR_LOCKED_WORD = "old_or_locked_word"
    PASSWORD = "password"
    MACROS = "macros"
    TOO_LARGE = "too_large"
    TOO_LONG = "too_long"
    BROKEN = "broken"
    NO_TEXT = "no_text"
    GARBLED = "garbled"  # the letters of the file do not say which characters they are
    TOO_MANY = "too_many"  # the user keeps as many contracts as one may
    DELETED = "deleted"


class Clause(Schema):
    clause_id: NonEmpty
    number: str | None  # as printed: "4.2"
    part: str | None = None  # an annex, or one of two languages with the same numbers
    heading: str | None = None
    text: NonEmpty
    start: NonNegativeInt  # character offsets in the extracted text, for highlighting
    end: PositiveInt
    page: PositiveInt | None = None

    @model_validator(mode="after")
    def _offsets_are_ordered(self) -> Self:
        if self.end <= self.start:
            raise ValueError("a clause must end after it starts")
        return self


class ParsedContract(Schema):
    """``masked`` records that personal data was replaced by placeholders before any model sees it."""

    document_id: NonEmpty
    text_sha256: Sha256
    languages: tuple[Language, ...]
    clauses: tuple[Clause, ...]
    masked: bool
    dated: date | None = None  # the date at the top of the contract, if there is one
    warnings: tuple[ParseWarning, ...] = ()


class FindingKind(StrEnum):
    AMBIGUOUS = "ambiguous"
    POSSIBLY_UNFAIR = "possibly_unfair"
    CONFLICT_WITH_LAW = "conflict_with_law"
    MISSING_PROVISION = "missing_provision"


class Finding(Schema):
    finding_id: NonEmpty
    author: AgentId
    kind: FindingKind
    title: NonEmpty
    explanation: NonEmpty
    clause_ids: tuple[NonEmpty, ...] = ()
    claim_ids: tuple[NonEmpty, ...] = ()  # the legal basis, as claims the fact checker verifies
    withdrawn: bool = False  # taken back by its author after the legal basis was corrected

    @model_validator(mode="after")
    def _has_a_basis(self) -> Self:
        needs_law = self.kind in (FindingKind.CONFLICT_WITH_LAW, FindingKind.MISSING_PROVISION)
        if needs_law and not self.claim_ids:
            raise ValueError(f"a finding of kind {self.kind} must name its legal basis")
        if self.kind is not FindingKind.MISSING_PROVISION and not self.clause_ids:
            raise ValueError(f"a finding of kind {self.kind} must point to a clause")
        return self

    @property
    def in_words(self) -> str:
        return f"{self.title}. {self.explanation}"


def finding_status(finding: Finding, claims: Mapping[str, StatementStatus]) -> StatementStatus:
    """A finding is always a judgement, and never more certain than the claims it rests on."""
    basis = {claims[claim_id] for claim_id in finding.claim_ids}
    if finding.withdrawn or StatementStatus.REJECTED in basis:
        return StatementStatus.REJECTED
    if StatementStatus.UNCONFIRMED in basis:
        return StatementStatus.UNCONFIRMED
    return StatementStatus.INTERPRETATION


class Obligation(Schema):
    party: NonEmpty
    duty: NonEmpty
    deadline: str | None = None


class ClauseReview(Schema):
    """The reviewer's result for one clause. Every clause gets one, also when nothing is wrong with it."""

    clause_id: NonEmpty
    summary: NonEmpty
    obligations: tuple[Obligation, ...] = ()
    finding_ids: tuple[NonEmpty, ...] = ()


class RiskLevel(StrEnum):
    CRITICAL = "critical"
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"
    INFORMATIONAL = "informational"


class Confidence(StrEnum):
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


class RiskAssessment(Schema):
    """Severity and confidence are separate: "severe but unsure" must stay visible as exactly that."""

    finding_id: NonEmpty
    level: RiskLevel
    confidence: Confidence
    confidence_reason: NonEmpty
    consequence: NonEmpty
    lawyer_question: str | None = None  # what to ask a lawyer about this finding

    @model_validator(mode="after")
    def _escalates_to_a_lawyer(self) -> Self:
        serious = self.level in (RiskLevel.CRITICAL, RiskLevel.HIGH)
        if (serious or self.confidence is Confidence.LOW) and not self.lawyer_question:
            raise ValueError("a serious or uncertain risk must say what a lawyer should review")
        return self
