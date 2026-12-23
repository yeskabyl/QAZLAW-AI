"""The measuring tools. A tool that cannot report a failure is worse than none. The law here is invented."""

from datetime import date

import pytest
from pydantic import ValidationError

from app.database.law_index import StoredPassage
from app.evaluation.citations import CitedArticle, is_found, quotes_of, spoiled_citations, survives
from app.evaluation.results import Origin, Result, as_table
from app.evaluation.search import draw_cases
from app.schemas.base import Language
from app.schemas.legal import Citation
from tests.unit.builders import QUOTE, TODAY, evidence

ONE = evidence(
    evidence_id="T0000000001:36:rus:2026-09-06:aaaaaaaa",
    text="1. Срок проверки не превышает 3 месяцев со дня её начала.\n2. Вымышленный второй пункт о сроках.",
)
TWO = evidence(
    evidence_id="T0000000001:37:rus:2026-09-06:aaaaaaaa",
    article="37",
    text="Вымышленная вторая статья не говорит ничего о проверках и содержит число 45.",
)


def test_a_true_citation_survives_so_the_measurement_could_also_fail() -> None:
    citation = Citation(evidence_id="e1", quote=QUOTE)
    assert survives(citation, [evidence()], TODAY)
    assert is_found(citation, evidence(), TODAY)
    # An old edition is found, but it is not good enough for a verified fact.
    old = evidence(next_edition_date=date(2026, 12, 1))
    assert is_found(citation, old, TODAY)
    assert not survives(citation, [old], TODAY)


def test_every_way_to_spoil_a_citation_is_tried_and_really_changes_it() -> None:
    articles = [CitedArticle(item, quotes_of(item.text)[0]) for item in (ONE, TWO)]
    spoiled = spoiled_citations(articles)
    assert spoiled.keys() == {
        "one digit changed",
        "the word «не» left out",
        "words in another order",
        "true words, wrong article",
        "an article that does not exist",
    }
    for name, citations in spoiled.items():
        for citation, source in citations:
            assert not (citation.quote in source.text and citation.evidence_id == source.evidence_id), name
            assert not survives(citation, [source], TODAY), name


def test_the_same_seed_draws_the_same_queries() -> None:
    passages = [
        StoredPassage(("T1", str(n)), f"Название {n}", f"Срок сдачи {n} составляет 1{n} дней после подписи.")
        for n in range(1, 9)
    ] + [StoredPassage(("T1", "9"), "Название 1", "Здесь упомянут коносамент и больше ничего.")]
    first = draw_cases(passages, Language.RU)
    assert first == draw_cases(passages, Language.RU)
    kinds = {case.kind for case in first}
    assert kinds == {"title", "rare word", "words around a number"}
    [same_title] = [case for case in first if case.text == "Название 1"]
    assert same_title.articles == {("T1", "1"), ("T1", "9")}  # finding either is right
    assert "коносамент" in {case.text for case in first if case.kind == "rare word"}
    assert "составляет" not in {case.text for case in first if case.kind == "rare word"}  # not rare


def test_a_result_is_a_number_or_a_reason_and_a_missed_target_is_visible() -> None:
    good = Result(metric="1. Test", what="something", origin=Origin.LAW, count=10, share=0.9, target=0.9)
    bad = good.model_copy(update={"share": 0.89})
    open_ = Result(metric="1. Test", what="something", origin=Origin.AI, needs="a Claude API key")
    assert [item.verdict for item in (good, bad, open_)] == ["reached", "MISSED", "not measured"]
    table = as_table([good, bad, open_])
    assert "MISSED" in table
    assert "needs a Claude API key" in table
    for wrong in ({"share": None}, {"needs": "a key"}):
        with pytest.raises(ValidationError):
            Result.model_validate(good.model_dump() | wrong)
