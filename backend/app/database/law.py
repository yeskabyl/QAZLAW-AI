"""Our copy of the legislation in PostgreSQL: the side that the importer writes to."""

from collections.abc import AsyncIterator, Iterable, Mapping, Sequence
from contextlib import asynccontextmanager
from datetime import date, datetime
from typing import Any
from uuid import UUID

from pydantic import AwareDatetime, HttpUrl
from sqlalchemy import func, insert, select, text, update
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.dialects.postgresql import insert as insert_or_skip

from app.database.engine import Sessions
from app.database.models import LawArticle, LawEdition, LawEditionArticle, LawImport, LawPassage
from app.database.tasks import transaction
from app.knowledge.act import READING, ParsedArticle
from app.knowledge.library import ImportResult, NewEdition, Passage, StoredEdition, article_id
from app.schemas.base import ActId, Language, NonEmpty, Schema
from app.schemas.legal import ActStatus, Notice

_IMPORT_LOCK = 7_154_001  # any fixed number; two imports at once would do the same work twice


class NewestEdition(Schema):
    """An act on the page that shows what we cover."""

    act_id: ActId
    title: NonEmpty
    act_type: str
    act_number: str | None
    adoption_date: date | None
    edition_date: date
    source_url: HttpUrl
    status: ActStatus
    status_checked_at: AwareDatetime


class PostgresLibrary:
    """Implements ``LawLibrary``."""

    def __init__(self, sessions: Sessions) -> None:
        self._sessions = sessions

    @asynccontextmanager
    async def exclusive(self) -> AsyncIterator[bool]:
        """Holds the right to import. ``False`` means that another process is importing now."""
        async with self._sessions() as session:
            taken = bool(await session.scalar(text(f"SELECT pg_try_advisory_lock({_IMPORT_LOCK})")))
            try:
                yield taken
            finally:
                if taken:
                    await session.execute(text(f"SELECT pg_advisory_unlock({_IMPORT_LOCK})"))

    async def editions(self, act_id: str, language: Language) -> Sequence[StoredEdition]:
        async with transaction(self._sessions) as session:
            rows = await session.scalars(
                select(LawEdition)
                .where(LawEdition.act_id == act_id, LawEdition.language == language)
                .order_by(LawEdition.edition_date, LawEdition.active, LawEdition.retrieved_at)
            )
            return [
                StoredEdition(
                    str(row.id),
                    str(row.document_id),
                    row.edition_date,
                    row.content_sha256,
                    row.reading,
                    row.active,
                )
                for row in rows
            ]

    async def numbers(self, edition_id: str) -> frozenset[str]:
        async with transaction(self._sessions) as session:
            return frozenset(
                await session.scalars(
                    select(LawEditionArticle.number).where(LawEditionArticle.edition_id == UUID(edition_id))
                )
            )

    async def without_vectors(self, article_ids: Iterable[str], model_id: str) -> frozenset[str]:
        wanted = frozenset(article_ids)
        async with transaction(self._sessions) as session:
            present = await session.scalars(
                select(LawPassage.article_id).where(
                    LawPassage.article_id.in_(wanted), LawPassage.model == model_id
                )
            )
            return wanted - frozenset(present)

    async def add_articles(
        self,
        act_id: str,
        language: Language,
        articles: Mapping[str, tuple[ParsedArticle, Sequence[Passage]]],
        model_id: str,
    ) -> None:
        async with transaction(self._sessions) as session:
            await session.execute(
                insert_or_skip(LawArticle).on_conflict_do_nothing(),
                [
                    {
                        "id": key,
                        "act_id": act_id,
                        "language": language,
                        "number": article.number,
                        "title": article.title,
                        "text": article.text,
                    }
                    for key, (article, _) in articles.items()
                ],
            )
            statement = insert_or_skip(LawPassage)
            await session.execute(
                statement.on_conflict_do_update(
                    index_elements=[LawPassage.article_id, LawPassage.position],
                    set_={name: statement.excluded[name] for name in ("text", "model", "vector")},
                ),
                [
                    {
                        "article_id": key,
                        "position": position,
                        "text": passage.text,
                        "model": model_id,
                        "vector": passage.vector,
                    }
                    for key, (_, passages) in articles.items()
                    for position, passage in enumerate(passages)
                ],
            )

    async def publish(self, edition: NewEdition, days: Iterable[date]) -> None:
        document, parsed = edition.document, edition.parsed
        same_act = (LawEdition.act_id == document.act_id, LawEdition.language == document.language)
        async with transaction(self._sessions) as session:
            await session.execute(
                update(LawEdition)
                .where(*same_act, LawEdition.edition_date == document.edition_date)
                .values(active=False)
            )
            row = LawEdition(
                act_id=document.act_id,
                language=document.language,
                edition_date=document.edition_date,
                content_sha256=edition.content_sha256,
                reading=READING,
                document_id=UUID(document.document_id),
                title=document.title,
                act_type=document.act_type,
                act_number=document.act_number,
                adoption_date=document.adoption_date,
                applies_since=edition.applies_since,
                source_url=str(document.source_url),
                retrieved_at=document.retrieved_at,
                status=document.status,
                status_checked_at=document.retrieved_at,
                out_of_force_since=edition.out_of_force_since,
                notices=_as_json(parsed.notices),
            )
            session.add(row)
            await session.flush()
            await session.execute(
                insert(LawEditionArticle),
                [
                    {
                        "edition_id": row.id,
                        "number": article.number,
                        "article_id": article_id(document.act_id, document.language, article),
                        "position": position,
                        "anchor": article.anchor,
                        "headings": list(article.headings),
                        "notices": _as_json(article.notices),
                        "conflicting": article.number in edition.conflicting,
                    }
                    for position, article in enumerate(parsed.articles)
                ],
            )
            known = sorted(set(days) | {document.edition_date})
            for stored in await session.scalars(select(LawEdition).where(*same_act)):
                stored.next_edition_date = next((day for day in known if day > stored.edition_date), None)

    async def checked(
        self, edition_id: str, status: ActStatus, at: datetime, notices: Mapping[str, Sequence[Notice]]
    ) -> None:
        async with transaction(self._sessions) as session:
            row = await session.get_one(LawEdition, UUID(edition_id))
            row.status, row.status_checked_at = status, at
            row.next_edition_date = None  # the source shows this edition as the current one
            ended = status in (ActStatus.REPEALED, ActStatus.TERMINATED)
            row.out_of_force_since = row.edition_date if ended else None
            articles = select(LawEditionArticle).where(LawEditionArticle.edition_id == row.id)
            for article in await session.scalars(articles):
                found = _as_json(notices.get(article.number, ()))
                if article.notices != found:
                    article.notices = found

    async def doubt(self, edition_id: str, since: date) -> None:
        async with transaction(self._sessions) as session:
            await session.execute(
                update(LawEdition).where(LawEdition.id == UUID(edition_id)).values(next_edition_date=since)
            )

    async def set_start(self, act_id: str, start: date | None) -> None:
        async with transaction(self._sessions) as session:
            await session.execute(
                update(LawEdition).where(LawEdition.act_id == act_id).values(applies_since=start)
            )

    async def start_of(self, act_id: str) -> date | None:
        async with transaction(self._sessions) as session:
            return await session.scalar(
                select(LawEdition.applies_since).where(LawEdition.act_id == act_id).limit(1)
            )

    async def report(self, result: ImportResult) -> None:
        async with transaction(self._sessions) as session:
            session.add(
                LawImport(
                    act_id=result.act_id,
                    language=result.language,
                    outcome=result.outcome,
                    edition_date=result.edition_date,
                    articles=result.articles,
                    new_articles=result.new_articles,
                    problems=list(result.problems),
                    warnings=list(result.warnings),
                )
            )

    async def newest(self, language: Language, until: date) -> Sequence[NewestEdition]:
        """The last edition of every act that has begun by that day. The source also shows future ones."""
        query = (
            select(LawEdition)
            .ext(distinct_on(LawEdition.act_id))
            .where(LawEdition.active, LawEdition.language == language)
            .order_by(
                LawEdition.act_id, (LawEdition.edition_date <= until).desc(), LawEdition.edition_date.desc()
            )
        )
        async with transaction(self._sessions) as session:
            rows = await session.scalars(query)
            found = [NewestEdition.model_validate(row, from_attributes=True) for row in rows]
        return sorted(found, key=lambda item: item.title)

    async def last_check(self) -> datetime | None:
        """The oldest of the last checks of the acts: at least so fresh is everything."""
        newest = select(func.max(LawEdition.status_checked_at)).where(LawEdition.active)
        per_text = newest.group_by(LawEdition.act_id, LawEdition.language).subquery()
        async with transaction(self._sessions) as session:
            checked: datetime | None = await session.scalar(select(func.min(per_text.c[0])))
        return checked

    async def last_reports(self) -> Sequence[LawImport]:
        """The newest report line of every act and language."""
        newest = (
            select(LawImport)
            .ext(distinct_on(LawImport.act_id, LawImport.language))
            .order_by(LawImport.act_id, LawImport.language, LawImport.at.desc())
        )
        async with transaction(self._sessions) as session:
            return list(await session.scalars(newest))


def _as_json(notices: Iterable[Notice]) -> list[Any]:
    return [notice.model_dump(mode="json") for notice in notices]
