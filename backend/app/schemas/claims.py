"""Legal issues, claims, their verification, and the label the user finally sees.

An agent can say what kind of claim it is making. It cannot say that the claim is verified: only
``classify`` assigns that label, from the fact checker's results.
"""

from collections.abc import Iterable, Mapping
from enum import StrEnum
from graphlib import CycleError, TopologicalSorter
from typing import Self

from pydantic import Field, PositiveInt, model_validator

from app.schemas.base import AgentId, NonEmpty, Schema
from app.schemas.legal import Citation, CitationCheck, CitationProblem


class LegalIssue(Schema):
    """One legal question that the request raises, and the provisions that bear on it."""

    issue_id: NonEmpty
    question: NonEmpty
    context: str = ""  # who the parties are, what relationship they have, which branch of law applies
    evidence_ids: tuple[NonEmpty, ...] = ()  # most relevant first
    open_points: tuple[NonEmpty, ...] = ()  # what the search did not settle


class ClaimKind(StrEnum):
    LEGAL_RULE = "legal_rule"  # what a provision says
    INTERPRETATION = "interpretation"  # what it means for these facts
    ASSUMPTION = "assumption"  # a fact taken as given
    MISSING_INFORMATION = "missing_information"  # a fact we need and do not have


class Claim(Schema):
    claim_id: NonEmpty
    revision: PositiveInt = 1
    author: AgentId
    kind: ClaimKind
    text: NonEmpty
    citations: tuple[Citation, ...] = ()
    depends_on: tuple[NonEmpty, ...] = ()
    withdrawn: bool = False  # taken back by its author; kept, so that the trace stays complete

    @model_validator(mode="after")
    def _is_grounded(self) -> Self:
        if self.kind is ClaimKind.LEGAL_RULE and not self.citations:
            raise ValueError("a legal rule needs at least one citation")
        if self.kind is ClaimKind.INTERPRETATION and not (self.citations or self.depends_on):
            raise ValueError("an interpretation needs a citation or a claim it builds on")
        return self


class Support(StrEnum):
    """Does the cited text support the claim? This is the fact checker's reading, not a string match."""

    SUPPORTED = "supported"
    PARTIAL = "partial"
    UNSUPPORTED = "unsupported"
    CONTRADICTED = "contradicted"


class ClaimVerification(Schema):
    claim_id: NonEmpty
    revision: PositiveInt  # a verdict on an earlier wording says nothing about a rewritten claim
    citation_checks: tuple[CitationCheck, ...] = ()
    support: Support | None = None  # None if no model has judged it, for example because a quote is wrong
    conflicts_with: tuple[NonEmpty, ...] = ()  # claims that cannot be true together with this one
    basis: Mapping[str, PositiveInt] = Field(default_factory=dict)  # other claims it relied on: ID, revision
    reason: NonEmpty


class StatementStatus(StrEnum):
    VERIFIED_FACT = "verified_fact"
    INTERPRETATION = "interpretation"
    ASSUMPTION = "assumption"
    MISSING_INFORMATION = "missing_information"
    UNCONFIRMED = "unconfirmed"  # shown as unverified, disputed or possibly outdated, with the reason
    REJECTED = "rejected"  # kept in the trace, never shown as an answer


FABRICATED = frozenset({CitationProblem.UNKNOWN_EVIDENCE, CitationProblem.QUOTE_NOT_FOUND})


def is_current(claim: Claim, verification: ClaimVerification | None, claims: Mapping[str, Claim]) -> bool:
    """Is the verdict about the present wording, both of the claim and of those it was compared with?"""
    return (
        verification is not None
        and verification.revision == claim.revision
        and all(
            key in claims and claims[key].revision == revision for key, revision in verification.basis.items()
        )
    )


def _own_status(
    claim: Claim, verification: ClaimVerification | None, claims: Mapping[str, Claim]
) -> StatementStatus:
    if claim.withdrawn:
        return StatementStatus.REJECTED
    if claim.kind is ClaimKind.ASSUMPTION:
        return StatementStatus.ASSUMPTION
    if claim.kind is ClaimKind.MISSING_INFORMATION:
        return StatementStatus.MISSING_INFORMATION
    if verification is None or not is_current(claim, verification, claims):
        return StatementStatus.UNCONFIRMED

    problems = {problem for check in verification.citation_checks for problem in check.problems}
    if problems & FABRICATED or verification.support in (Support.UNSUPPORTED, Support.CONTRADICTED):
        return StatementStatus.REJECTED
    checked = {check.citation for check in verification.citation_checks}
    if (
        problems
        or verification.conflicts_with
        or verification.support is not Support.SUPPORTED
        or not checked.issuperset(claim.citations)
    ):
        return StatementStatus.UNCONFIRMED
    if claim.kind is ClaimKind.LEGAL_RULE:
        return StatementStatus.VERIFIED_FACT
    return StatementStatus.INTERPRETATION


def classify(
    claims: Iterable[Claim], verifications: Mapping[str, ClaimVerification]
) -> dict[str, StatementStatus]:
    """Label every claim. A claim is never more certain than the claims it builds on."""
    by_id = {claim.claim_id: claim for claim in claims}
    graph = {claim_id: set(claim.depends_on) for claim_id, claim in by_id.items()}
    unknown = {parent for parents in graph.values() for parent in parents} - by_id.keys()
    if unknown:
        raise ValueError(f"claims depend on unknown claims: {sorted(unknown)}")
    try:
        order = list(TopologicalSorter(graph).static_order())
    except CycleError as error:
        raise ValueError(f"claims depend on each other in a circle: {error.args[1]}") from error

    status: dict[str, StatementStatus] = {}
    for claim_id in order:
        own = _own_status(by_id[claim_id], verifications.get(claim_id), by_id)
        inherited = {status[parent] for parent in graph[claim_id]}
        if StatementStatus.REJECTED in (own, *inherited):
            status[claim_id] = StatementStatus.REJECTED
        elif StatementStatus.UNCONFIRMED in (own, *inherited):
            status[claim_id] = StatementStatus.UNCONFIRMED
        else:
            status[claim_id] = own
    return status
