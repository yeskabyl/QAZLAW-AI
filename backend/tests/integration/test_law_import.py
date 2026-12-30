"""Importing legislation into PostgreSQL. The source and the acts are invented, the database is real."""

import hashlib
from collections.abc import Iterable, Mapping, Sequence
from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy import func, select

from app.core.container import Container
from app.database.law import PostgresLibrary
from app.database.models import LawArticle, LawEdition, LawEditionArticle, LawImport, LawPassage
from app.knowledge.act import READING, ParsedAct, parse_act
from app.knowledge.acts import Act
from app.knowledge.importer import Importer
from app.knowledge.library import ImportResult, Outcome
from app.knowledge.source import SourceDocument, SourceEdition
from app.ports import SourceUnavailable
from app.schemas.base import Language
from app.schemas.legal import ActStatus, Notice

pytestmark = pytest.mark.asyncio(loop_scope="session")

ACT = Act(
    act_id="T0000000001",
    applies_since=date(2020, 1, 1),
    basis="Invented for this test.",
    article="1",
    quote="вводится в действие с 1 января 2020 года",
    history_since=date(2026, 1, 1),
)
FIRST, SECOND, THIRD = date(2026, 1, 10), date(2026, 3, 1), date(2026, 6, 1)
START = "Настоящий Закон вводится в действие с 1 января 2020 года."
TEXTS = {"1": START, "2": "Второй текст.", "3": "Третий текст."}
RU, KZ = Language.RU, Language.KZ


def page(language: Language, texts: Mapping[str, str], extra: str = "") -> str:
    def heading(number: str) -> str:
        return f"Статья {number}. Название" if language is RU else f"{number}-бап. Тақырып"

    body = "".join(f"<h3>{heading(number)}</h3><p>{text}</p>" for number, text in texts.items())
    return f"<article>{body}{extra}</article>"


class Site:
    """Plays the source: a list of records for each language, the newest one current."""

    def __init__(self) -> None:
        self.records: dict[Language, list[SourceDocument]] = {RU: [], KZ: []}
        self.down: set[Language] = set()
        self.publications: dict[str, date] = {}  # of the laws that change the act

    def add(self, day: date, texts: Mapping[str, str], extra: str = "", only: Language | None = None) -> None:
        for language in (only,) if only else (RU, KZ):
            number = (1000 if language is RU else 2000) + len(self.records[language])
            self.records[language].append(
                SourceDocument.model_validate(
                    {
                        "document_id": f"00000000-0000-0000-0000-{number:012}",
                        "act_id": ACT.act_id,
                        "language": language,
                        "edition_date": day,
                        "status": ActStatus.IN_FORCE,
                        "title": "Вымышленный закон",
                        "act_type": "Закон",
                        "act_number": "1",
                        "adoption_date": None,
                        "html": page(language, texts, extra),
                        "source_url": f"https://example.org/{language}",
                        "retrieved_at": datetime.now(UTC),
                    }
                )
            )

    async def current(self, act_id: str, language: Language) -> SourceDocument:
        if language in self.down:
            raise SourceUnavailable("the site is down")
        return self.records[language][-1].model_copy(update={"retrieved_at": datetime.now(UTC)})

    async def editions(self, document_id: str) -> Sequence[SourceEdition]:
        records = next(
            items for items in self.records.values() if any(i.document_id == document_id for i in items)
        )
        return [
            SourceEdition(
                document_id=item.document_id,
                edition_date=item.edition_date,
                is_current=item is records[-1],
                status=item.status,
            )
            for item in records
        ]

    async def published(self, number: str, adopted: date) -> date | None:
        return self.publications.get(number)

    async def fetch(self, document_id: str) -> SourceDocument:
        return next(i for items in self.records.values() for i in items if i.document_id == document_id)


class CountingEmbedder:
    """Vectors without meaning. It remembers what it had to read."""

    model_id = "counting"

    def __init__(self) -> None:
        self.read: list[str] = []
        self.fails_after: int | None = None

    def embed_passages(self, texts: Sequence[str]) -> Sequence[Sequence[float]]:
        if self.fails_after is not None and len(self.read) >= self.fails_after:
            raise RuntimeError("power cut")
        self.read += texts
        return [[float(hashlib.sha256(text.encode()).digest()[0]), *[0.0] * 1023] for text in texts]

    def embed_queries(self, texts: Sequence[str]) -> Sequence[Sequence[float]]:
        raise NotImplementedError


class World:
    def __init__(self, container: Container) -> None:
        self.container = container
        self.site = Site()
        self.embedder = CountingEmbedder()
        self.library = PostgresLibrary(container.sessions)
        self.importer = Importer(self.site, self.library, self.embedder)

    def adopt(self, site: Site) -> "World":
        """The next run of the program, which remembers nothing of the last one."""
        self.site = site
        self.importer = Importer(site, self.library, self.embedder)
        return self

    async def update(self, act: Act = ACT) -> dict[Language, ImportResult]:
        return {result.language: result for result in await self.importer.update(act)}

    async def edition(self, language: Language = RU, day: date | None = None) -> LawEdition:
        """The active edition, the newest one unless a day is given."""
        rows = select(LawEdition).where(LawEdition.language == language, LawEdition.active)
        rows = rows.where(LawEdition.edition_date == day) if day else rows
        async with self.container.sessions() as session:
            found = await session.scalar(rows.order_by(LawEdition.edition_date.desc()).limit(1))
        assert found is not None
        return found

    async def texts(self, language: Language = RU, day: date | None = None) -> dict[str, str]:
        edition = await self.edition(language, day)
        async with self.container.sessions() as session:
            rows = await session.execute(
                select(LawEditionArticle.number, LawArticle.text)
                .join(LawArticle, LawArticle.id == LawEditionArticle.article_id)
                .where(LawEditionArticle.edition_id == edition.id)
            )
            return {number: text for number, text in rows}

    async def notices(self, number: str, language: Language = RU, day: date | None = None) -> list[Notice]:
        edition = await self.edition(language, day)
        async with self.container.sessions() as session:
            found = await session.scalar(
                select(LawEditionArticle.notices).where(
                    LawEditionArticle.edition_id == edition.id, LawEditionArticle.number == number
                )
            )
        return [Notice.model_validate(notice) for notice in found or ()]

    async def count(self, table: type[LawPassage | LawEdition | LawImport]) -> int:
        async with self.container.sessions() as session:
            return await session.scalar(select(func.count()).select_from(table)) or 0


@pytest.fixture
def world(container: Container) -> World:
    return World(container)


def outcomes(results: Iterable[ImportResult]) -> list[Outcome]:
    return [result.outcome for result in results]


async def test_a_second_import_reads_nothing_again(world: World) -> None:
    world.site.add(FIRST, TEXTS)
    first = await world.update()
    assert outcomes(first.values()) == [Outcome.IMPORTED, Outcome.IMPORTED]
    assert first[RU].articles == first[RU].new_articles == 3
    assert len(world.embedder.read) == 6
    checked = (await world.edition()).status_checked_at

    second = await world.update()
    assert outcomes(second.values()) == [Outcome.UNCHANGED, Outcome.UNCHANGED]
    assert len(world.embedder.read) == 6
    assert (await world.edition()).status_checked_at > checked
    assert await world.count(LawEdition) == 2
    assert await world.count(LawImport) == 4


async def test_a_new_edition_costs_only_the_articles_that_changed(world: World) -> None:
    world.site.add(FIRST, TEXTS)
    await world.update()
    world.embedder.read.clear()
    world.site.add(SECOND, TEXTS | {"2": "Второй текст, изменённый."})
    results = await world.update()

    assert results[RU].new_articles == 1
    assert world.embedder.read == [
        "Название\nВторой текст, изменённый.",
        "Тақырып\nВторой текст, изменённый.",
    ]
    assert (await world.edition()).edition_date == SECOND
    assert (await world.edition(day=FIRST)).next_edition_date == SECOND
    assert (await world.texts(day=FIRST))["2"] == "Второй текст."


async def test_a_text_corrected_without_a_new_date_replaces_the_old_one(world: World) -> None:
    world.site.add(FIRST, TEXTS)
    await world.update()
    world.site.add(FIRST, TEXTS | {"3": "Третий текст без опечатки."})
    await world.update()
    assert (await world.texts())["3"] == "Третий текст без опечатки."
    assert await world.count(LawEdition) == 4  # the old rows stay, but are no longer active


async def test_after_a_correction_of_our_rules_every_edition_is_read_again(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Otherwise a mistake in the text stays for as long as the page of the source is the same."""
    world.site.add(FIRST, TEXTS | {"2": "Вторая статья. С ошибкой."})
    world.site.add(SECOND, TEXTS | {"2": "Второй текст. С ошибкой."})
    await world.update()
    await world.importer.import_history(ACT)
    old = (await world.edition()).id

    def corrected(source: str, language: Language) -> ParsedAct:
        return parse_act(source.replace(" С ошибкой.", " Без ошибки."), language)

    monkeypatch.setattr("app.knowledge.importer.parse_act", corrected)
    for module in ("app.knowledge.importer", "app.database.law"):
        monkeypatch.setattr(f"{module}.READING", READING + 1)
    world.embedder.read.clear()
    assert outcomes((await world.update()).values()) == [Outcome.IMPORTED, Outcome.IMPORTED]
    assert outcomes(await world.importer.import_history(ACT)) == [Outcome.IMPORTED, Outcome.IMPORTED]

    assert (await world.texts())["2"] == "Второй текст. Без ошибки."
    assert (await world.texts(day=FIRST))["2"] == "Вторая статья. Без ошибки."
    assert (await world.edition(day=FIRST)).next_edition_date == SECOND
    assert (await world.edition()).id != old
    assert len(world.embedder.read) == 4  # one article in two languages and two editions
    assert outcomes((await world.update()).values()) == [Outcome.UNCHANGED, Outcome.UNCHANGED]
    assert await world.importer.import_history(ACT) == []


async def test_a_page_that_fails_a_check_leaves_the_old_edition_and_marks_it(world: World) -> None:
    world.site.add(FIRST, TEXTS)
    await world.update()
    world.site.add(SECOND, {"1": START, "3": "Третий текст."})  # article 2 got lost
    results = await world.update()

    assert outcomes(results.values()) == [Outcome.REFUSED, Outcome.REFUSED]
    assert results[RU].problems[0] == "article 2 is missing and no note explains it"
    edition = await world.edition()
    assert (edition.edition_date, edition.next_edition_date) == (FIRST, SECOND)
    assert (await world.texts())["2"] == "Второй текст."

    for records in world.site.records.values():
        records.pop()  # the source takes the page back
    await world.update()
    assert (await world.edition()).next_edition_date is None


async def test_an_older_edition_does_not_replace_a_newer_one(world: World) -> None:
    world.site.add(SECOND, TEXTS)
    await world.update()
    world.site.add(FIRST, TEXTS | {"2": "Старый текст."})  # the source shows it as the current one
    results = await world.update()
    assert outcomes(results.values()) == [Outcome.REFUSED, Outcome.REFUSED]
    assert "went back from 2026-03-01 to 2026-01-10" in results[RU].problems[0]
    edition = await world.edition()
    assert (edition.edition_date, edition.next_edition_date) == (SECOND, SECOND), "nobody may rely on it"


async def test_an_edition_that_has_not_begun_yet_is_not_shown_as_the_current_one(world: World) -> None:
    world.site.add(FIRST, TEXTS)
    await world.update()
    world.site.add(SECOND, TEXTS | {"2": "Будущий текст."})
    await world.update()

    async def shown(day: date) -> list[date]:
        return [item.edition_date for item in await world.library.newest(RU, until=day)]

    assert await shown(SECOND - timedelta(days=1)) == [FIRST]
    assert await shown(SECOND) == [SECOND]


async def test_an_inserted_article_that_gets_lost_is_noticed(world: World) -> None:
    """Without 2-1 there is no gap in the numbers, so only a comparison can show it."""
    world.site.add(FIRST, TEXTS, only=RU)
    world.site.add(FIRST, {"1": START, "2": "Мәтін.", "2-1": "Қосымша.", "3": "Мәтін."}, only=KZ)
    results = await world.update()
    assert results[RU].outcome is Outcome.REFUSED
    assert "article 2-1 is in the other language" in results[RU].problems[0]
    assert results[KZ].outcome is Outcome.IMPORTED

    await world.importer.update(ACT)
    world.site.add(SECOND, TEXTS)
    assert "article 2-1 is in the edition of 2026-01-10" in (await world.update())[KZ].problems[0]


async def test_a_condition_printed_in_one_language_counts_for_both(world: World) -> None:
    remark = '<font color="#FF0000">Статья 3 вводится в действие после введения в действие закона.</font>'
    world.site.add(FIRST, TEXTS, extra=f"<p>{remark}</p>", only=RU)
    world.site.add(FIRST, TEXTS, only=KZ)
    await world.update()
    assert await world.notices("3", RU) == await world.notices("3", KZ) != []
    assert await world.notices("2", KZ) == []


def footnote(number: str) -> str:
    return (
        f'<p class="note">Сноска. Статья {number} с изменением, внесенным Законом РК от 01.03.2026 '
        "№ 9-VIII (вводится в действие по истечении десяти календарных дней после дня его первого "
        "официального опубликования).</p>"
    )


async def test_a_wording_printed_too_early_is_marked_until_it_applies(world: World) -> None:
    """The edition is dated with the day on which the law was signed. The law applies later."""
    world.site.add(FIRST, TEXTS)
    await world.update()
    world.site.add(SECOND, TEXTS | {"3": "Новый третий текст."}, extra=footnote("3"), only=RU)
    world.site.add(SECOND, TEXTS | {"3": "Жаңа үшінші мәтін."}, only=KZ)
    first = await world.update()
    for language in (RU, KZ):
        [notice] = await world.notices("3", language)
        assert (notice.applies_from, notice.effective_from) == (None, None)  # it is not published yet
        assert first[language].warnings == ()  # this will settle itself, so nobody has to look at it
    assert await world.notices("2") == []

    world.site.publications["9-VIII"] = date(2026, 3, 4)
    results = await World(world.container).adopt(world.site).update()
    assert outcomes(results.values()) == [Outcome.UNCHANGED, Outcome.UNCHANGED]
    for language in (RU, KZ):
        [notice] = await world.notices("3", language)
        assert notice.applies_from == date(2026, 3, 15)


async def test_a_change_that_is_only_announced_does_not_make_the_printed_wording_early(
    world: World,
) -> None:
    law = "Закона РК от 01.03.2026 № 9-VIII (вводится в действие с 01.01.2027)."
    remark = f'<p><font color="#FF0000">Пункт 1 предусматривается в редакции {law}</font></p>'
    note = f'<p class="note">Сноска. Статья 3 с изменениями, внесенными в соответствии с редакцией {law}</p>'
    world.site.add(date(2026, 3, 1), TEXTS, extra=remark + note)
    await world.update()
    [notice] = await world.notices("3")
    assert (notice.effective_from, notice.applies_from) == (date(2027, 1, 1), None)


async def test_an_early_change_of_the_whole_text_concerns_every_article(world: World) -> None:
    world.site.publications["9-VIII"] = date(2026, 3, 4)
    world.site.add(date(2026, 3, 1), TEXTS)
    for language, records in world.site.records.items():
        html = records[-1].html.replace("<article>", f"<article>{footnote('всего текста')}")
        world.site.records[language][-1] = records[-1].model_copy(update={"html": html})
    await world.update()
    for number in TEXTS:
        assert [notice.applies_from for notice in await world.notices(number)] == [date(2026, 3, 15)]


async def test_the_start_of_an_act_counts_only_while_the_act_says_so(world: World) -> None:
    world.site.add(FIRST, TEXTS)
    await world.update()
    assert (await world.edition(KZ)).applies_since == date(2020, 1, 1)
    world.site.add(SECOND, TEXTS | {"1": "Другие слова."})
    results = await world.update()
    assert (await world.edition()).applies_since is None
    assert "no longer says" in results[RU].warnings[0]


async def test_nothing_changes_while_the_source_is_down(world: World) -> None:
    world.site.add(FIRST, TEXTS)
    await world.update()
    world.site.add(SECOND, TEXTS | {"2": "Новый текст."})
    world.site.down = {KZ}
    results = await world.update()
    assert [(item.language, item.outcome) for item in results.values()] == [(KZ, Outcome.UNAVAILABLE)]
    assert (await world.edition()).edition_date == FIRST


async def test_an_interrupted_import_goes_on_where_it_stopped(world: World) -> None:
    many = {"1": START} | {str(number): f"Текст номер {number}." for number in range(2, 41)}
    world.site.add(FIRST, many)
    world.embedder.fails_after = 32
    with pytest.raises(RuntimeError):
        await world.update()
    assert await world.count(LawEdition) == 0  # nothing is visible yet

    world.embedder.fails_after = None
    results = await world.update()
    assert results[RU].new_articles == 40 - 32
    assert len(world.embedder.read) == 80
    assert len(await world.texts()) == 40


async def test_past_editions_are_imported_with_the_days_on_which_they_end(world: World) -> None:
    world.site.add(date(2025, 5, 1), TEXTS | {"2": "Слишком старый."})
    world.site.add(date(2025, 12, 1), TEXTS | {"2": "Действовал в начале 2026 года."})
    world.site.add(SECOND, TEXTS | {"2": "Одна запись.", "3": "Одинаково."})
    world.site.add(SECOND, TEXTS | {"2": "Другая запись.", "3": "Одинаково."})
    world.site.add(THIRD, TEXTS)
    await world.update()
    results = await world.importer.import_history(ACT)

    assert [(item.language, item.edition_date) for item in results if item.language is RU] == [
        (RU, date(2025, 12, 1)),
        (RU, SECOND),
    ]
    assert (await world.edition(day=date(2025, 12, 1))).next_edition_date == SECOND
    assert (await world.edition(day=SECOND)).next_edition_date == THIRD
    assert (await world.texts(day=SECOND))["2"] == "Другая запись."  # the record created last
    edition = await world.edition(day=SECOND)
    async with world.container.sessions() as session:
        conflicting = await session.scalars(
            select(LawEditionArticle.number).where(
                LawEditionArticle.edition_id == edition.id, LawEditionArticle.conflicting
            )
        )
        assert list(conflicting) == ["2"]
    assert await world.importer.import_history(ACT) == []  # nothing is left to do


async def test_only_one_import_runs_at_a_time(world: World) -> None:
    async with world.library.exclusive() as first, world.library.exclusive() as second:
        assert (first, second) == (True, False)
    async with world.library.exclusive() as again:
        assert again
