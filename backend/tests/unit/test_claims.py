"""The label a user sees comes from checks, never from the agent that wrote the claim."""

import pytest
from pydantic import ValidationError

from app.schemas.base import AgentId
from app.schemas.claims import Claim, ClaimKind, StatementStatus, Support, classify
from app.schemas.legal import CitationProblem
from tests.unit.builders import reading, rule, verdict


@pytest.mark.parametrize("kind", [ClaimKind.LEGAL_RULE, ClaimKind.INTERPRETATION])
def test_a_statement_about_the_law_needs_a_basis(kind: ClaimKind) -> None:
    with pytest.raises(ValidationError):
        Claim(claim_id="c1", author=AgentId.LEGAL_ANALYST, kind=kind, text="Trust me.")


def test_a_checked_and_supported_rule_is_a_verified_fact() -> None:
    claim = rule()
    assert classify([claim], {"c1": verdict(claim)}) == {"c1": StatementStatus.VERIFIED_FACT}


def test_an_unchecked_claim_is_unconfirmed() -> None:
    assert classify([rule()], {}) == {"c1": StatementStatus.UNCONFIRMED}


@pytest.mark.parametrize(
    ("support", "problems", "expected"),
    [
        (None, (CitationProblem.UNKNOWN_EVIDENCE,), StatementStatus.REJECTED),
        (Support.SUPPORTED, (CitationProblem.QUOTE_NOT_FOUND,), StatementStatus.REJECTED),
        (Support.UNSUPPORTED, (), StatementStatus.REJECTED),
        (Support.CONTRADICTED, (), StatementStatus.REJECTED),
        (Support.PARTIAL, (), StatementStatus.UNCONFIRMED),
        (Support.SUPPORTED, (CitationProblem.CURRENCY_UNCONFIRMED,), StatementStatus.UNCONFIRMED),
        (Support.SUPPORTED, (CitationProblem.NOT_IN_FORCE,), StatementStatus.UNCONFIRMED),
        (Support.SUPPORTED, (CitationProblem.UNOFFICIAL_LANGUAGE,), StatementStatus.UNCONFIRMED),
    ],
)
def test_a_model_cannot_overrule_a_failed_check(
    support: Support | None, problems: tuple[CitationProblem, ...], expected: StatementStatus
) -> None:
    claim = rule()
    assert classify([claim], {"c1": verdict(claim, support, problems)}) == {"c1": expected}


def test_a_verdict_must_cover_every_citation() -> None:
    claim = rule()
    unchecked = verdict(claim).model_copy(update={"citation_checks": ()})
    assert classify([claim], {"c1": unchecked}) == {"c1": StatementStatus.UNCONFIRMED}


def test_a_verdict_on_the_old_wording_does_not_cover_the_new_one() -> None:
    first, second = rule(revision=1), rule(revision=2)
    assert classify([second], {"c1": verdict(first)}) == {"c1": StatementStatus.UNCONFIRMED}


def test_conflicting_claims_are_not_presented_as_settled() -> None:
    a, b = rule("a"), rule("b")
    checks = {"a": verdict(a, conflicts_with=("b",)), "b": verdict(b, conflicts_with=("a",))}
    assert set(classify([a, b], checks).values()) == {StatementStatus.UNCONFIRMED}


def test_a_conclusion_is_no_more_certain_than_what_it_rests_on() -> None:
    base, middle, end = rule("base"), reading("middle", "base"), reading("end", "middle")
    checks = {"middle": verdict(middle), "end": verdict(end)}

    verified = classify([end, middle, base], checks | {"base": verdict(base)})
    assert verified["end"] is StatementStatus.INTERPRETATION

    refuted = classify([end, middle, base], checks | {"base": verdict(base, Support.CONTRADICTED)})
    assert refuted["end"] is StatementStatus.REJECTED


def test_circular_or_missing_foundations_are_errors() -> None:
    with pytest.raises(ValueError, match="circle"):
        classify([reading("a", "b"), reading("b", "a")], {})
    with pytest.raises(ValueError, match="unknown"):
        classify([reading("a", "nowhere")], {})
