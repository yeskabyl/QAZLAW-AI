"""Keeps our copy of the legislation equal to the source, or says why it is not.

An edition becomes visible in one step, after every check has passed. If a check fails, the edition we
have stays. It is then marked as outdated, so that nobody sees it as confirmed.
"""

import asyncio
from collections.abc import Iterable, Mapping, Sequence
from datetime import UTC, date, datetime
from itertools import batched

from app.knowledge.act import READING, ParsedAct, ParsedArticle, parse_act, sort_key
from app.knowledge.acts import Act
from app.knowledge.adilet import records_for
from app.knowledge.amendments import Amendment, first_day, fixed_start, recent_amendments
from app.knowledge.chunks import split_article, to_embed
from app.knowledge.library import (
    ImportResult,
    NewEdition,
    Outcome,
    Passage,
    StoredEdition,
    article_id,
    content_hash,
)
from app.knowledge.notices import NoticeKind, classify
from app.knowledge.source import SourceDocument, SourceEdition
from app.ports import Embedder, LawLibrary, LegalSource, PassageTooLong, SourceUnavailable
from app.schemas.base import Language
from app.schemas.legal import Notice, comparable

LANGUAGES = (Language.RU, Language.KZ)
_OURS = "№"  # begins the notices that the importer adds; those of the publisher begin with a word
_ARTICLES_AT_ONCE = 16  # after each portion the work is saved, so an interrupted import goes on from there


class Importer:
    def __init__(self, source: LegalSource, library: LawLibrary, embedder: Embedder) -> None:
        self._source = source
        self._library = library
        self._embedder = embedder
        self._published: dict[Amendment, date | None] = {}

    async def update(self, act: Act) -> list[ImportResult]:
        """Bring both languages of an act to the current edition."""
        documents: dict[Language, SourceDocument] = {}
        results: list[ImportResult] = []
        for language in LANGUAGES:
            try:
                documents[language] = await self._source.current(act.act_id, language)
            except SourceUnavailable as error:
                results.append(
                    ImportResult(act.act_id, language, Outcome.UNAVAILABLE, problems=(str(error),))
                )
        if len(documents) == len(LANGUAGES):  # each language is checked against the other
            results += await self._update_both(act, documents)
        for result in results:
            await self._library.report(result)
        return results

    async def import_history(self, act: Act) -> list[ImportResult]:
        """Import the past editions that applied on ``act.history_since`` or later."""
        results: list[ImportResult] = []
        if act.history_since is None:
            return results
        for language in LANGUAGES:
            stored = await self._library.editions(act.act_id, language)
            if not stored:
                continue  # the current edition was refused, so there is nothing to compare with
            start = await self._library.start_of(act.act_id)
            editions = await self._source.editions(stored[-1].document_id)
            known = {(item.edition_date, item.document_id) for item in stored if item.reading == READING}
            for day in _days_with_editions(editions, act.history_since):
                records = records_for(editions, day)
                if any((day, record.document_id) in known or record.is_current for record in records):
                    continue
                result = await self._import_past(act, language, records, start, editions)
                await self._library.report(result)
                results.append(result)
        return results

    async def _update_both(
        self, act: Act, documents: Mapping[Language, SourceDocument]
    ) -> list[ImportResult]:
        parsed = {language: parse_act(document.html, language) for language, document in documents.items()}
        start, warnings = _start_of(act, parsed[Language.RU])
        try:
            for language, document in documents.items():
                parsed[language] = await self._note_early_wordings(parsed[language], document.edition_date)
        except SourceUnavailable as error:
            return [
                ImportResult(act.act_id, language, Outcome.UNAVAILABLE, problems=(str(error),))
                for language in documents
            ]
        same_date = len({document.edition_date for document in documents.values()}) == 1
        if same_date:
            russian, kazakh = parsed[Language.RU], parsed[Language.KZ]
            parsed = {
                Language.RU: _share_notices(russian, kazakh),
                Language.KZ: _share_notices(kazakh, russian),
            }
        results = []
        for language, document in documents.items():
            stored = await self._library.editions(act.act_id, language)
            newest = next((item for item in reversed(stored) if item.active), None)
            other = parsed[Language.KZ if language is Language.RU else Language.RU] if same_date else None
            result = await self._update_one(document, parsed[language], other, newest, start)
            if result.outcome is not Outcome.REFUSED:
                warnings_here = (*result.warnings, *warnings) if language is Language.RU else result.warnings
                result = _with_warnings(result, warnings_here)
            results.append(result)
        await self._library.set_start(act.act_id, start)
        return results

    async def _update_one(
        self,
        document: SourceDocument,
        parsed: ParsedAct,
        other: ParsedAct | None,
        newest: StoredEdition | None,
        start: date | None,
    ) -> ImportResult:
        def result(outcome: Outcome, new_articles: int = 0, problems: Iterable[str] = ()) -> ImportResult:
            return ImportResult(
                document.act_id,
                document.language,
                outcome,
                document.edition_date,
                len(parsed.articles),
                new_articles,
                tuple(problems),
            )

        if newest and (newest.edition_date, newest.content_sha256, newest.reading) == (
            document.edition_date,
            content_hash(document),
            READING,
        ):
            notices = {article.number: article.notices for article in parsed.articles}
            await self._library.checked(newest.edition_id, document.status, document.retrieved_at, notices)
            return result(Outcome.UNCHANGED)

        problems = list(parsed.problems)
        if other:
            problems += _missing(parsed, _numbers(other), "the other language")
        if newest:
            before = await self._library.numbers(newest.edition_id)
            problems += _missing(parsed, before, f"the edition of {newest.edition_date}")
            if document.edition_date < newest.edition_date:
                problems.append(f"the source went back from {newest.edition_date} to {document.edition_date}")
        new_articles = 0
        if not problems:
            try:
                editions = await self._source.editions(document.document_id)
                new_articles = await self._store_articles(document, parsed)
            except SourceUnavailable as error:
                return result(Outcome.UNAVAILABLE, problems=[str(error)])
            except PassageTooLong as error:
                problems.append(str(error))
        if problems:
            if newest:
                await self._library.doubt(newest.edition_id, max(document.edition_date, newest.edition_date))
            return result(Outcome.REFUSED, problems=problems)

        days = {edition.edition_date for edition in editions}
        await self._library.publish(NewEdition(document, parsed, start), days)
        return _with_warnings(result(Outcome.IMPORTED, new_articles), _to_look_at(parsed))

    async def _import_past(
        self,
        act: Act,
        language: Language,
        records: Sequence[SourceEdition],
        start: date | None,
        editions: Sequence[SourceEdition],
    ) -> ImportResult:
        day = records[0].edition_date
        try:
            documents = [await self._source.fetch(record.document_id) for record in records]
        except SourceUnavailable as error:
            return ImportResult(act.act_id, language, Outcome.UNAVAILABLE, day, problems=(str(error),))
        # The site shows the record that was created last.
        *others, document = (item for item in documents if item.language is language)
        parsed = parse_act(document.html, language)
        problems = parsed.problems
        new_articles = 0
        if not problems:
            try:
                parsed = await self._note_early_wordings(parsed, day)
                new_articles = await self._store_articles(document, parsed)
            except SourceUnavailable as error:
                return ImportResult(act.act_id, language, Outcome.UNAVAILABLE, day, problems=(str(error),))
            except PassageTooLong as error:
                problems = (str(error),)
        if problems:
            return ImportResult(act.act_id, language, Outcome.REFUSED, day, problems=problems)
        conflicting = _differences(parsed, [parse_act(item.html, language) for item in others])
        days = {edition.edition_date for edition in editions}
        await self._library.publish(NewEdition(document, parsed, start, conflicting), days)
        warnings = [f"article {number} has two wordings for this date" for number in sorted(conflicting)]
        return ImportResult(
            act.act_id,
            language,
            Outcome.IMPORTED,
            day,
            len(parsed.articles),
            new_articles,
            warnings=(*warnings, *_to_look_at(parsed)),
        )

    async def _note_early_wordings(self, parsed: ParsedAct, edition_date: date) -> ParsedAct:
        """Add a notice to every article whose newest wording is printed before it starts to apply."""
        everywhere = await self._too_early(parsed.footnotes, edition_date)
        articles = []
        for article in parsed.articles:
            # If a remark announces the change for that day, the printed wording is still the old one.
            announced = {notice.effective_from for notice in article.notices} - {None}
            early = [*await self._too_early(article.footnotes, edition_date), *everywhere]
            notices = (*article.notices, *(item for item in early if item.applies_from not in announced))
            articles.append(article.model_copy(update={"notices": notices}))
        return parsed.model_copy(update={"articles": tuple(articles)})

    async def _too_early(self, footnotes: Iterable[str], edition_date: date) -> list[Notice]:
        found = []
        for law in recent_amendments(footnotes, edition_date):
            start = await self._first_day(law)
            if start is None or start > edition_date:
                found.append(Notice(text=f"{_OURS} {law.number}: {law.start}", applies_from=start))
        return found

    async def _first_day(self, law: Amendment) -> date | None:
        if stated := fixed_start(law.start):
            return stated
        if law not in self._published:
            self._published[law] = await self._source.published(law.number, law.adopted)
        published = self._published[law]
        return first_day(law.start, published) if published else None

    async def _store_articles(self, document: SourceDocument, parsed: ParsedAct) -> int:
        """Store the texts we do not have yet, with their vectors. Nothing refers to them until later."""
        by_id = {article_id(document.act_id, document.language, item): item for item in parsed.articles}
        missing = await self._library.without_vectors(by_id, self._embedder.model_id)
        for portion in batched((key for key in by_id if key in missing), _ARTICLES_AT_ONCE):
            pieces = {key: split_article(by_id[key].title, by_id[key].text) for key in portion}
            texts = [to_embed(by_id[key].title, text) for key in portion for text in pieces[key]]
            vectors = iter(await asyncio.to_thread(self._embedder.embed_passages, texts))
            passages = {key: [Passage(text, next(vectors)) for text in pieces[key]] for key in portion}
            await self._library.add_articles(
                document.act_id,
                document.language,
                {key: (by_id[key], passages[key]) for key in portion},
                self._embedder.model_id,
            )
        return len(missing)


def _start_of(act: Act, russian: ParsedAct) -> tuple[date | None, tuple[str, ...]]:
    """The day since when the act applies, if the words that say so are still in it."""
    if act.quote is None:
        return act.applies_since, ()
    article = next((item for item in russian.articles if item.number == act.article), None)
    if article and comparable(act.quote) in comparable(article.text):
        return act.applies_since, ()
    return None, (f"article {act.article} no longer says when the act starts to apply",)


def _numbers(parsed: ParsedAct) -> frozenset[str]:
    return frozenset(article.number for article in parsed.articles)


def _missing(parsed: ParsedAct, expected: frozenset[str], where: str) -> list[str]:
    """Articles that should be here. Inserted numbers like 133-1 leave no gap when they get lost."""
    lost = expected - _numbers(parsed)
    explained = parsed.explained
    return [
        f"article {number} is in {where}, but not here, and no note explains it"
        for number in sorted(lost, key=sort_key)
        if number not in explained and number.split("-")[0] not in explained
    ]


def _share_notices(parsed: ParsedAct, other: ParsedAct) -> ParsedAct:
    """A condition that is printed in only one language counts for both: it is the same law."""
    theirs = {article.number: article.notices for article in other.articles}

    def complete(article: ParsedArticle) -> ParsedArticle:
        dates = {_when(notice) for notice in article.notices if not notice.only_information}
        added = [
            notice
            for notice in theirs.get(article.number, ())
            if not notice.only_information and _when(notice) not in dates
        ]
        return article.model_copy(update={"notices": (*article.notices, *added)}) if added else article

    return parsed.model_copy(update={"articles": tuple(map(complete, parsed.articles))})


def _when(notice: Notice) -> tuple[date | None, date | None]:
    return notice.effective_from, notice.applies_from


def _differences(parsed: ParsedAct, others: Iterable[ParsedAct]) -> frozenset[str]:
    """Articles whose words are not the same in all records of one date."""
    own = {article.number: comparable(article.text) for article in parsed.articles}
    return frozenset(
        number
        for other in others
        for number, text in {item.number: comparable(item.text) for item in other.articles}.items()
        if own.get(number, text) != text
    )


def _days_with_editions(editions: Iterable[SourceEdition], since: date) -> list[date]:
    """The days on which an edition starts, from the one that applied on ``since``."""
    days = sorted({edition.edition_date for edition in editions})
    before = [day for day in days if day <= since]
    return before[-1:] + [day for day in days if since < day <= datetime.now(UTC).date()]


def _to_look_at(parsed: ParsedAct) -> tuple[str, ...]:
    def unknown(notices: Iterable[Notice], where: str) -> list[str]:
        return [
            f"unknown notice {where}: {notice.text[:200]}"
            for notice in notices
            if classify(notice.text) is NoticeKind.UNKNOWN and not notice.text.startswith(_OURS)
        ]

    found = unknown(parsed.notices, "about the act")
    for article in parsed.articles:
        found += unknown(article.notices, f"at article {article.number}")
    return tuple(found)


def _with_warnings(result: ImportResult, warnings: tuple[str, ...]) -> ImportResult:
    return ImportResult(
        result.act_id,
        result.language,
        result.outcome,
        result.edition_date,
        result.articles,
        result.new_articles,
        result.problems,
        warnings,
    )
