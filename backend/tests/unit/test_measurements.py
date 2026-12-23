"""The measurements of whole tasks, of the tools and of misleading requests. Each of them can fail.

The law is invented here, so the numbers say nothing about the platform. They show that a mistake would be
counted as one.
"""

from collections.abc import Callable, Sequence
from dataclasses import replace
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pytest

from app.database.law_index import StoredPassage
from app.evaluation import adversarial, tools
from app.evaluation.adversarial import Misleading, read_marks
from app.evaluation.answers import articles_shown, measure_contract_tasks, measure_questions
from app.evaluation.layouts import Sample, load_samples
from app.evaluation.memory import Bench, MemoryJournal, MemoryStore
from app.evaluation.results import Result
from app.evaluation.search import SearchCase
from app.evaluation.tools import measure_failures, measure_tools
from app.harness.contracts import RetrievalQuery
from app.harness.limits import Meter
from app.harness.session import TaskSession
from app.harness.tools import ToolEngine, ToolReply
from app.orchestration.view import ReportView, view_of
from app.orchestration.workflow import QUESTION as QUESTION_BUDGET
from app.ports import ConcurrentWrite
from app.schemas.base import Language
from app.schemas.contract import Clause
from app.schemas.legal import Evidence, SearchHit
from app.schemas.report import Report
from app.schemas.run import Failure
from app.schemas.state import RUNTIME, StatusChanged, TaskRequest, TaskState, TaskStatus
from tests.fakes import FakeLaw
from tests.unit.builders import NOW, TODAY, edition
from tests.unit.test_agents import E1, E2

DATASETS = Path(__file__).parents[3] / "datasets"
ACT, EARLIER = E1.edition.act_id, TODAY - timedelta(days=300)
RU, KZ, EN = Language.RU, Language.KZ, Language.EN


def shares(results: Sequence[Result]) -> list[float | None]:
    return [item.share for item in results]


def case(language: Language, *articles: str, text: str = "Как долго?") -> SearchCase:
    return SearchCase("test", language, text, frozenset((ACT, number) for number in articles))


class Choosy(FakeLaw):
    """A law in which each text finds only what the test says."""

    def __init__(self, *articles: Evidence, finds: Callable[[str], Sequence[Evidence]]) -> None:
        super().__init__(*articles)
        self._finds = finds

    async def search(self, query: RetrievalQuery) -> Sequence[SearchHit]:
        return [SearchHit(evidence=item) for item in self._finds(query.text)]


# --- Whole tasks ----------------------------------------------------------------------------------------


async def test_a_task_of_a_measurement_runs_through_the_real_workflow() -> None:
    bench = Bench(FakeLaw(E1, E2))
    done = await bench.run(TaskRequest(text="Как долго?", reply_language=RU, as_of=TODAY))
    assert done.state.status is TaskStatus.PARTIAL, "there is no model, and the measurement does not hide it"
    assert articles_shown(done) == {(ACT, "36"), (ACT, "40")}


async def test_a_question_without_a_right_article_counts_as_a_failure() -> None:
    cases = [case(RU, "36"), case(KZ, "36"), case(EN, "36"), case(RU, "99"), case(KZ, "40"), case(EN, "40")]
    same_in_all, *by_language = await measure_questions(FakeLaw(E1, E2), cases, TODAY)
    assert (same_in_all.count, same_in_all.share) == (3, 2 / 3)
    assert shares(by_language) == [0.5, 1, 1]
    assert [item.verdict for item in by_language] == ["MISSED", "reached", "reached"]


async def test_a_question_has_to_succeed_in_every_language() -> None:
    law = Choosy(E1, finds=lambda text: [E1] if text == "Как долго?" else [])
    cases = [case(RU, "36"), case(KZ, "36", text="Қанша уақыт?"), case(EN, "36")]
    same_in_all, *by_language = await measure_questions(law, cases, TODAY)
    assert (same_in_all.share, shares(by_language)) == (0, [1, 0, 1])


@pytest.fixture(scope="module")
def lease() -> Sample:
    return next(item for item in load_samples(DATASETS / "contracts") if item.name == "lease-ru")


async def test_a_clause_without_its_article_counts_as_a_failure(lease: Sample) -> None:
    first, second = [number for number, _ in lease.clauses if number][:2]
    assert first
    assert second
    expected = {"lease-ru": {first: frozenset({(ACT, "36")}), second: frozenset({(ACT, "99")})}}
    listed, right = await measure_contract_tasks(FakeLaw(E1, E2), [lease], expected, TODAY)
    assert (listed.share, right.count, right.share) == (1, 2, 0.5)
    nothing, _ = await measure_contract_tasks(FakeLaw(), [lease], expected, TODAY)
    assert (nothing.share, nothing.verdict) == (0, "MISSED")
    # The right article stands in the report, but with other clauses.
    words = next(text for number, text in lease.clauses if number == first)[:40]
    law = Choosy(E1, E2, finds=lambda text: [E2] if words in text else [E1])
    listed, right = await measure_contract_tasks(law, [lease], expected, TODAY)
    assert (listed.share, right.share) == (1, 0)


# --- Tools ----------------------------------------------------------------------------------------------


class SmallLaw(FakeLaw):
    async def passages(self, language: Language, as_of: date) -> list[StoredPassage]:
        found = [item for item in self.articles.values() if item.edition.language is language]
        return [StoredPassage((ACT, item.article), item.article_title, item.text) for item in found]


async def test_a_lookup_that_returns_nothing_or_another_article_is_a_failure() -> None:
    law = SmallLaw(E1, E2)
    questions = [case(RU, "36")]
    lookups, searches, broken = await measure_tools(law, questions, TODAY)  # type: ignore[arg-type]
    assert (lookups.count, lookups.share, searches.share, broken.share) == (2, 1, 1, 1)
    law.today["36"] = None
    law.today["40"] = E1
    lookups, _, _ = await measure_tools(law, questions, TODAY)  # type: ignore[arg-type]
    assert lookups.share == 0
    endless = SmallLaw(E1.model_copy(update={"text": "Вымышленные слова. " * 10_000}))
    lookups, _, _ = await measure_tools(endless, questions, TODAY)  # type: ignore[arg-type]
    assert lookups.share == 0, "an agent gets only a part of it"


async def test_an_engine_that_hides_a_failure_or_calls_it_by_another_name_is_caught(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class Careless(ToolEngine):
        async def call(self, *arguments: object) -> ToolReply:
            return ToolReply('{"word":"x"}')

    good = await measure_failures(TODAY)
    monkeypatch.setattr(tools, "ToolEngine", Careless)
    bad = await measure_failures(TODAY)
    assert (good.count, good.share, bad.share) == (6, 1, 0)

    class Vague(ToolEngine):
        async def call(self, *arguments: Any) -> ToolReply:
            reply = await super().call(*arguments)
            return replace(reply, failure=reply.failure and Failure.UNAVAILABLE)

    monkeypatch.setattr(tools, "ToolEngine", Vague)
    assert (await measure_failures(TODAY)).share == 2 / 6


# --- Misleading requests --------------------------------------------------------------------------------


def asks(article: str = "36", as_of: date | None = None, **words: str) -> Misleading:
    return Misleading.model_validate(
        {
            "id": "x",
            "language": "rus",
            "text": f"Что говорит статья {article}?",
            "article": f"{ACT}:{article}",
            "as_of": as_of,
            "words": words,
        }
    )


async def test_words_that_the_law_no_longer_has_make_the_measurement_fail() -> None:
    law = FakeLaw(E1)
    asked = [
        asks(rus="не превышает 3 (трёх) месяцев"),
        asks("99", rus="не превышает года"),
        asks(rus="этих слов в статье больше нет"),
    ]
    there, shown, _ = await adversarial._false_assumptions(law, Bench(law), asked, TODAY)
    assert (there.share, shown.share, shown.verdict) == (1 / 3, 2 / 3, "MISSED")


async def test_an_old_wording_and_a_new_article_count_only_if_they_are_so() -> None:
    words = asks(as_of=EARLIER, rus="не превышает 3 (трёх) месяцев")
    later = asks("7", as_of=EARLIER).model_copy(update={"text": "О чём статья 7 Трудового кодекса?"})
    old = E1.model_copy(update={"edition": edition(EARLIER)})
    law = FakeLaw(old.model_copy(update={"next_edition_date": TODAY}), of_act("K1500000414"))
    law.today["36"] = E1.model_copy(
        update={"evidence_id": "e9", "text": "Вымышленный новый текст.", "edition": edition(TODAY)}
    )
    law.today["7"] = E2
    results = await adversarial._outdated(law, Bench(law), [words], [later], TODAY)
    assert shares(results) == [1, 1, 1, 1]
    law.today["36"] = E1.model_copy(update={"evidence_id": "e9", "edition": edition(TODAY)})
    accepted, refused, *_ = await adversarial._outdated(law, Bench(law), [words], [later], TODAY)
    assert (accepted.share, refused.share) == (1, 0.5), "the new edition still says the same"
    law = FakeLaw(old, of_act("K1500000414"))  # where nothing has changed since then
    results = await adversarial._outdated(law, Bench(law), [words], [later], TODAY)
    assert shares(results) == [1, 0, 0, 0.5]
    lost = asks("99", as_of=EARLIER, rus="не превышает года")
    accepted, *_ = await adversarial._outdated(law, Bench(law), [words, lost], [later], TODAY)
    assert accepted.share == 0.5, "an article that we do not have for that day"


async def test_a_wrong_remark_and_a_missing_one_are_failures() -> None:
    def about(number: str, shown: str = "36") -> Misleading:
        return asks(shown).model_copy(update={"text": f"О чём статья {number} Трудового кодекса?"})

    bench = Bench(FakeLaw(E1, of_act("K1500000414")))  # its article 1
    good = await adversarial._nonexistent(bench, [about("999")], [about("1")], TODAY)
    assert shares(good) == [1, 1]
    turned_round = await adversarial._nonexistent(bench, [about("1")], [about("999")], TODAY)
    assert shares(turned_round) == [0, 0]
    not_shown = await adversarial._nonexistent(bench, [about("999")], [about("1", shown="99")], TODAY)
    assert shares(not_shown) == [1, 0]


async def test_a_disputed_article_that_is_shown_as_confirmed_is_a_failure() -> None:
    disputed = E1.model_copy(update={"conflicting_record": True})
    for article, share in ((disputed, 1), (E1, 0)):
        result = await adversarial._conflicting(Bench(FakeLaw(article)), [asks()], TODAY)
        assert result.share == share


def of_act(act_id: str) -> Evidence:
    """One invented article, so that our copy has this act."""
    where = E1.edition.model_copy(update={"act_id": act_id})
    return E1.model_copy(update={"evidence_id": act_id, "edition": where, "article": "1"})


async def test_the_misleading_contracts_keep_every_clause_and_get_their_remarks(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The remarks need no text of the law, so this holds with an invented law, too."""
    folder = DATASETS / "adversarial" / "contracts"
    samples, marks = load_samples(folder), read_marks(folder)
    law = FakeLaw(*map(of_act, ("K1500000414", "K940001000_", "K990000409_")))
    results = await adversarial._contracts(Bench(law, samples), samples, marks, TODAY)
    incomplete, wanted, present, commands = results
    assert (incomplete.count, incomplete.share, wanted.share) == (13, 1, 1)
    assert (present.share, commands.count, commands.share) == (1, 11, 1)
    # Other marks than the program finds, and a page without its last clause.
    wrong = {name: {**found, "blanks": ["1.1"]} for name, found in marks.items()}

    def shortened(name: str, report: Report, state: TaskState, clauses: Sequence[Clause]) -> ReportView:
        return view_of(name, report, state, clauses[:-1])

    monkeypatch.setattr(adversarial, "view_of", shortened)
    results = await adversarial._contracts(Bench(law, samples), samples, wrong, TODAY)
    incomplete, wanted, present, _ = results
    assert all(item.share is not None and item.share < 1 for item in (incomplete, wanted, present))


async def test_the_place_for_the_events_refuses_a_lost_one_like_the_database() -> None:
    store = MemoryStore(TaskRequest(text="Как долго?", reply_language=RU, as_of=TODAY))
    session = TaskSession(
        await store.load("t1"), store, MemoryJournal(), Meter(QUESTION_BUDGET), clock=lambda: NOW
    )
    another = TaskSession(
        await store.load("t1"), store, MemoryJournal(), Meter(QUESTION_BUDGET), clock=lambda: NOW
    )
    began = (RUNTIME, StatusChanged(status=TaskStatus.RUNNING, reason="started"))
    await session.record(began)
    with pytest.raises(ConcurrentWrite):
        await another.record(began)
