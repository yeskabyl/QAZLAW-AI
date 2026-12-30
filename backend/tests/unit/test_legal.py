"""Currency and citation checks: the part of fact checking that no model decides."""

import json
from datetime import date, timedelta
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.schemas.base import Language
from app.schemas.legal import (
    ActStatus,
    Citation,
    CitationProblem,
    Currency,
    CurrencyReason,
    Notice,
    check_citation,
    check_currency,
)
from tests.unit.builders import NOW, QUOTE, TODAY, edition, evidence


def problems(quote: str = QUOTE, evidence_id: str = "e1", **changes: object) -> tuple[CitationProblem, ...]:
    found = {"e1": evidence(**changes)}
    return check_citation(Citation(evidence_id=evidence_id, quote=quote), found, TODAY).problems


def accepts(text: str, quote: str) -> bool:
    try:
        return CitationProblem.QUOTE_NOT_FOUND not in problems(quote, text=text)
    except ValidationError:
        return False


def test_the_page_marks_exactly_the_quotes_that_the_check_accepts() -> None:
    """The page looks for a quote with its own code. These cases are also in ``web/tests/quote.test.ts``."""
    cases = json.loads((Path(__file__).parents[3] / "web/tests/quotes.json").read_text(encoding="utf-8"))
    assert [pair for pair in cases["found"] if not accepts(*pair)] == []
    assert [pair for pair in cases["missing"] if accepts(*pair)] == []


def test_a_fresh_edition_is_in_force() -> None:
    assert check_currency(evidence(), TODAY).currency is Currency.IN_FORCE


@pytest.mark.parametrize(
    "changes",
    [
        {"status": ActStatus.UNKNOWN},
        {"effective_date": None},
        {"next_edition_date": date(2026, 12, 1)},
        {"conflicting_record": True},
        {"notices": (Notice(text="Amended", effective_from=date(2026, 12, 1)),)},
        {"notices": (Notice(text="Applies after another law takes effect"),)},
        {"status_checked_at": NOW - timedelta(days=8)},
        {"edition": edition(on=date(2027, 1, 1))},
    ],
    ids=[
        "status",
        "no-effective-date",
        "later-edition",
        "two-texts",
        "missed-change",
        "condition",
        "stale",
        "future-edition",
    ],
)
def test_doubt_about_the_edition_is_never_reported_as_in_force(changes: dict[str, object]) -> None:
    assert check_currency(evidence(**changes), TODAY).currency is Currency.UNCONFIRMED


def test_a_text_that_the_source_changed_or_took_back_is_not_called_an_older_edition() -> None:
    source = evidence()
    ours = source.edition.edition_date
    changed = check_currency(source.model_copy(update={"next_edition_date": ours}), TODAY)
    assert (changed.currency, changed.why) == (Currency.UNCONFIRMED, CurrencyReason.SOURCE_CHANGED)
    later = {"next_edition_date": ours + timedelta(days=1)}
    outdated = check_currency(source.model_copy(update=later), TODAY)
    assert (outdated.currency, outdated.why) == (Currency.UNCONFIRMED, CurrencyReason.LATER_EDITION)


def test_an_announced_change_matters_only_from_its_date() -> None:
    source = evidence(
        notices=(Notice(text="Amended", effective_from=date(2027, 1, 1)),),
        status_checked_at=NOW + timedelta(days=8),
    )
    assert check_currency(source, date(2026, 12, 31)).currency is Currency.IN_FORCE
    assert check_currency(source, date(2027, 1, 1)).currency is Currency.UNCONFIRMED


def test_a_wording_printed_too_early_counts_only_from_its_date() -> None:
    notice = Notice(text="Printed on the day the law was signed.", applies_from=date(2026, 7, 21))
    article = evidence(edition=edition(on=date(2026, 7, 8)), notices=(notice,))
    assert check_currency(article, date(2026, 7, 20)).currency is Currency.UNCONFIRMED
    assert check_currency(article, date(2026, 7, 21)).currency is Currency.IN_FORCE


def test_a_notice_that_only_informs_changes_nothing() -> None:
    confirmed = Notice(text="Found constitutional.", only_information=True)
    assert check_currency(evidence(notices=(confirmed,)), TODAY).currency is Currency.IN_FORCE


def test_an_adopted_act_does_not_apply_before_its_effective_date() -> None:
    """The dates of the 2026 Constitution: adopted on 15 March, applied from 1 July."""
    source = evidence(edition=edition(on=date(2026, 3, 15)), effective_date=date(2026, 7, 1))
    assert check_currency(source, date(2026, 6, 30)).currency is Currency.NOT_IN_FORCE
    assert check_currency(source, date(2026, 7, 1)).currency is Currency.IN_FORCE


def test_a_repealed_act_was_in_force_before_its_repeal() -> None:
    repealed = evidence(status=ActStatus.REPEALED, out_of_force_since=date(2026, 12, 1))
    assert check_currency(repealed, date(2026, 11, 30)).currency is Currency.IN_FORCE
    assert check_currency(repealed, date(2026, 12, 1)).currency is Currency.NOT_IN_FORCE
    undated = evidence(status=ActStatus.REPEALED)
    assert check_currency(undated, TODAY).currency is Currency.NOT_IN_FORCE


def test_typography_does_not_break_a_correct_quote() -> None:
    assert problems('не превышает 3 (трёх) месяцев - кроме\n"особых случаев"') == ()
    latin_letters = QUOTE.replace("с", "c").replace("е", "e")
    assert latin_letters != QUOTE
    assert problems(latin_letters) == ()


@pytest.mark.parametrize(
    "quote",
    [
        "Срок проверки не превышает 6 (трёх) месяцев",
        "Срок проверки превышает 3 (трёх) месяцев",
        "Срок проверки не превышает 3 (трех) месяцев",
    ],
    ids=["digit", "negation", "letter"],
)
def test_a_changed_quote_is_not_found(quote: str) -> None:
    assert problems(quote) == (CitationProblem.QUOTE_NOT_FOUND,)


def test_evidence_that_was_never_retrieved_is_a_fabricated_citation() -> None:
    assert problems(evidence_id="e999") == (CitationProblem.UNKNOWN_EVIDENCE,)


def test_english_is_never_quoted_as_law() -> None:
    assert problems(edition=edition(language=Language.EN)) == (CitationProblem.UNOFFICIAL_LANGUAGE,)


def test_a_correct_quote_from_a_repealed_act_is_still_a_problem() -> None:
    assert problems(status=ActStatus.REPEALED) == (CitationProblem.NOT_IN_FORCE,)
