"""Search in real PostgreSQL. The acts are invented, and so is the "meaning" of their words."""

import re
from collections.abc import Sequence
from datetime import date

import pytest
from sqlalchemy import update

from app.core.container import Container
from app.database.law import PostgresLibrary
from app.database.law_index import PostgresLawIndex
from app.database.models import LawEdition, LawEditionArticle
from app.harness.contracts import RetrievalQuery
from app.knowledge.importer import Importer
from app.ports import SearchUnavailable
from app.schemas.base import Language
from app.schemas.legal import Currency, CurrencyReason, SearchHit, check_currency
from tests.integration.test_law_import import ACT, FIRST, KZ, RU, SECOND, START, THIRD, Site

pytestmark = pytest.mark.asyncio(loop_scope="session")

# Words with the same meaning point in the same direction, whatever their language.
MEANING = {
    0: "отпуск демалыс leave vacation",
    1: "зарплата жалақы wage pay",
    2: "увольнение жұмыстан dismissal",
    3: "аренда жалға lease",
}
DIRECTION = {word: number for number, words in MEANING.items() for word in words.split()}


class MeaningEmbedder:
    model_id = "meaning"

    def embed_passages(self, texts: Sequence[str]) -> Sequence[Sequence[float]]:
        return [self._vector(text) for text in texts]

    embed_queries = embed_passages

    def _vector(self, text: str) -> list[float]:
        vector = [0.0] * 1024
        vector[1023] = 0.1  # no text is without any direction
        for word in re.findall(r"\w+", text.lower()):
            if word in DIRECTION:
                vector[DIRECTION[word]] += 1
        length = sum(value * value for value in vector) ** 0.5
        return [value / length for value in vector]


class Library:
    def __init__(self, container: Container) -> None:
        self.site = Site()
        self.importer = Importer(self.site, PostgresLibrary(container.sessions), MeaningEmbedder())
        self.index = PostgresLawIndex(container.sessions, MeaningEmbedder)
        self.sessions = container.sessions

    async def add(self, day: date, russian: dict[str, str], kazakh: dict[str, str]) -> None:
        self.site.add(day, {"1": START} | russian, only=RU)
        self.site.add(day, {"1": "Бірінші мәтін."} | kazakh, only=KZ)
        results = await self.importer.update(ACT)
        assert all(not result.problems for result in results), results

    async def search(
        self,
        text: str,
        *languages: Language,
        as_of: date = date(2026, 12, 1),
        limit: int = 1,
        act_id: str | None = None,
    ) -> list[SearchHit]:
        query = RetrievalQuery(
            text=text, as_of=as_of, languages=languages or (RU,), limit=limit, act_id=act_id
        )
        return list(await self.index.search(query))


@pytest.fixture
def library(container: Container) -> Library:
    return Library(container)


RUSSIAN = {"2": "Работнику дают отпуск.", "3": "Зарплата раз в месяц.", "4": "Аренда на год."}
KAZAKH = {"2": "Қызметкерге демалыс беріледі.", "3": "Айына бір рет жалақы.", "4": "Бір жылға жалға."}


@pytest.mark.parametrize("text", ["vacation", "отпуск", "демалыс"])
async def test_a_question_in_any_language_finds_the_article_in_the_language_asked_for(
    library: Library, text: str
) -> None:
    await library.add(FIRST, RUSSIAN, KAZAKH)
    hits = await library.search(text, RU, KZ)
    assert [(hit.evidence.article, hit.evidence.edition.language) for hit in hits] == [("2", RU), ("2", KZ)]
    assert [hit.evidence.text for hit in hits] == [RUSSIAN["2"], KAZAKH["2"]]
    assert {hit.passage for hit in hits} == {None}  # short articles come whole


async def test_each_date_has_its_own_edition(library: Library) -> None:
    await library.add(FIRST, RUSSIAN, KAZAKH)
    await library.add(SECOND, RUSSIAN | {"2": "Отпуск стал длиннее."}, KAZAKH)

    async def answer(as_of: date) -> tuple[str, date, Currency]:
        [hit] = await library.search("отпуск", as_of=as_of)
        exact = await library.index.article(ACT.act_id, "2", RU, as_of)
        assert exact == hit.evidence
        return hit.evidence.text, hit.evidence.edition.edition_date, check_currency(exact, as_of).currency

    assert await answer(date(2026, 2, 28)) == (RUSSIAN["2"], FIRST, Currency.IN_FORCE)
    assert await answer(SECOND) == ("Отпуск стал длиннее.", SECOND, Currency.IN_FORCE)
    # Our copy starts later than this date. The oldest edition is shown, but not as confirmed.
    assert await answer(date(2025, 6, 1)) == (RUSSIAN["2"], FIRST, Currency.UNCONFIRMED)


async def test_an_article_whose_two_official_texts_disagree_is_never_confirmed(library: Library) -> None:
    russian = {"2": "Отпуск по статье 52.", "3": "Зарплата по статье 7."}
    await library.add(FIRST, russian, {"2": "51-бап бойынша демалыс.", "3": "7-бап бойынша жалақы."})
    await library.add(SECOND, russian, {"2": "52-бап бойынша демалыс.", "3": "8-бап бойынша жалақы."})

    async def doubts(number: str, language: Language, as_of: date) -> CurrencyReason:
        found = await library.index.article(ACT.act_id, number, language, as_of)
        assert found
        return check_currency(found, as_of).why

    for language in (RU, KZ):  # whichever text is cited, the reader hears of the other one
        assert await doubts("2", language, FIRST) is CurrencyReason.TWO_WORDINGS
        assert await doubts("3", language, FIRST) is CurrencyReason.CONFIRMED
        assert await doubts("2", language, SECOND) is CurrencyReason.CONFIRMED, "it was corrected"
        assert await doubts("3", language, SECOND) is CurrencyReason.TWO_WORDINGS

    # The source can also change a text without a new date. Then only the newer one counts.
    await library.add(SECOND, russian, {"2": "51-бап бойынша демалыс.", "3": "7-бап бойынша жалақы."})
    for language in (RU, KZ):
        assert await doubts("2", language, SECOND) is CurrencyReason.TWO_WORDINGS
        assert await doubts("3", language, SECOND) is CurrencyReason.CONFIRMED
    async with library.sessions.begin() as session:  # not the order of the rows decides, but this mark
        of_that_day = LawEdition.edition_date == SECOND, LawEdition.language == KZ
        await session.execute(update(LawEdition).where(*of_that_day).values(active=~LawEdition.active))
    assert await doubts("2", RU, SECOND) is CurrencyReason.CONFIRMED
    assert await doubts("3", RU, SECOND) is CurrencyReason.TWO_WORDINGS


async def test_an_article_with_two_records_for_one_date_is_never_confirmed(library: Library) -> None:
    await library.add(FIRST, RUSSIAN, KAZAKH)
    async with library.sessions.begin() as session:  # the importer sets this mark, see test_law_import.py
        await session.execute(
            update(LawEditionArticle).where(LawEditionArticle.number == "2").values(conflicting=True)
        )
    for number, reason in (("2", CurrencyReason.TWO_WORDINGS), ("3", CurrencyReason.CONFIRMED)):
        found = await library.index.article(ACT.act_id, number, RU, FIRST)
        assert found
        assert check_currency(found, FIRST).why is reason


async def test_a_corrected_text_replaces_the_old_one_in_search_too(library: Library) -> None:
    await library.add(FIRST, RUSSIAN, KAZAKH)
    assert (await library.search("отпуск"))[0].evidence.text == RUSSIAN["2"]
    await library.add(FIRST, RUSSIAN | {"2": "Отпуск без опечатки."}, KAZAKH)
    assert (await library.search("отпуск"))[0].evidence.text == "Отпуск без опечатки."
    async with library.sessions.begin() as session:  # not the order of the rows decides, but this mark
        await session.execute(
            update(LawEdition).where(LawEdition.language == RU).values(active=~LawEdition.active)
        )
    assert (await library.search("отпуск"))[0].evidence.text == RUSSIAN["2"]


async def test_a_rare_word_decides_between_articles_with_the_same_meaning(library: Library) -> None:
    same = {str(number): f"Аренда участка номер {number}." for number in range(2, 12)}
    kazakh = {str(number): "Жалға беру." for number in range(2, 12)}
    await library.add(FIRST, same | {"7": "Аренда и коносамент."}, kazakh)
    assert [hit.evidence.article for hit in await library.search("аренда коносамента")] == ["7"]


async def test_a_word_that_stands_only_in_the_title_counts_too(library: Library) -> None:
    named = "<h3>Статья 4. Коносамент</h3><p>Аренда.</p><h3>Статья 5. Название</h3><p>Аренда.</p>"
    library.site.add(FIRST, {"1": START, "2": "Аренда.", "3": "Аренда."}, extra=named, only=RU)
    library.site.add(FIRST, {str(number): "Жалға." for number in range(1, 6)}, only=KZ)
    await library.importer.update(ACT)
    assert [hit.evidence.article for hit in await library.search("аренда, коносамент")] == ["4"]


async def test_without_the_keyword_part_only_the_meaning_counts(library: Library) -> None:
    same = {str(number): "Аренда." for number in range(2, 9)}
    await library.add(FIRST, same | {"7": "Аренда и коносамент."}, dict.fromkeys(same, "Жалға."))
    plain = PostgresLawIndex(library.sessions, MeaningEmbedder, keyword_weight=0)
    query = RetrievalQuery(text="аренда, коносамент", as_of=FIRST, languages=(RU,), limit=1)
    assert [hit.evidence.article for hit in await plain.search(query)] != ["7"]
    assert [hit.evidence.article for hit in await library.index.search(query)] == ["7"]


async def test_a_long_article_comes_with_the_part_that_matches(library: Library) -> None:
    filler = " ".join(["Общие слова."] * 120)
    paragraphs = [f"1. {filler}", f"2. {filler}", "3. Отпуск переносят на другой срок.", f"4. {filler}"]
    long = "\n".join(paragraphs)
    await library.add(FIRST, {"2": "</p><p>".join(paragraphs)}, {"2": "Қысқа мәтін."})
    [hit] = await library.search("отпуск")
    assert hit.evidence.text == long
    assert hit.passage is not None
    assert "Отпуск переносят" in hit.passage
    assert len(hit.passage) < len(long)


async def test_a_search_in_one_act_leaves_the_others_out(library: Library) -> None:
    await library.add(FIRST, RUSSIAN, KAZAKH)
    assert await library.search("отпуск", act_id="T0000000002") == []
    assert len(await library.search("отпуск", act_id=ACT.act_id, limit=9)) == 4


async def test_evidence_takes_its_facts_from_the_database(library: Library) -> None:
    await library.add(FIRST, RUSSIAN, KAZAKH)
    await library.add(THIRD, RUSSIAN, KAZAKH)
    found = await library.index.article(ACT.act_id, "3", KZ, SECOND)
    assert found is not None
    assert re.fullmatch(r"T0000000001:3:kaz:2026-01-10:[0-9a-f]{8}", found.evidence_id)
    other = await library.index.article(ACT.act_id, "4", KZ, SECOND)
    assert other is not None and other.evidence_id[-8:] != found.evidence_id[-8:]  # from the words
    assert (found.act_title, found.article_title) == ("Вымышленный закон", "Тақырып")
    assert (found.effective_date, found.next_edition_date) == (ACT.applies_since, THIRD)
    assert await library.index.article(ACT.act_id, "99", KZ, SECOND) is None
    assert await library.index.article("T0000000002", "3", KZ, SECOND) is None
    assert [act.title for act in await library.index.acts(Language.EN)] == ["Вымышленный закон"]


async def test_an_empty_copy_of_the_law_is_an_error_and_not_an_empty_answer(library: Library) -> None:
    with pytest.raises(SearchUnavailable):
        await library.search("отпуск", RU, KZ)


async def test_vectors_of_another_model_are_never_compared(library: Library) -> None:
    class NewerModel(MeaningEmbedder):
        model_id = "newer"

    await library.add(FIRST, RUSSIAN, KAZAKH)
    index = PostgresLawIndex(library.sessions, NewerModel)
    with pytest.raises(SearchUnavailable):
        await index.search(RetrievalQuery(text="отпуск", as_of=FIRST, languages=(RU,), limit=1))
