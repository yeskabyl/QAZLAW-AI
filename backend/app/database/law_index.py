"""Search in our copy of the legislation: the reading side.

Everything is chosen for one date: each act in the latest edition that is dated on or before it. If our copy
starts later than that date, the oldest edition is returned, and ``check_currency`` reports it as not
confirmed.

The Kazakh and the Russian text of an article are the same law. So a question is compared with both, and the
result is returned in the language that was asked for.
"""

import asyncio
from collections import OrderedDict, defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from uuid import UUID

import numpy as np
from numpy.typing import NDArray
from sqlalchemy import and_, case, select, tuple_
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.database.engine import Sessions
from app.database.models import LawArticle, LawEdition, LawEditionArticle, LawPassage
from app.database.tasks import transaction
from app.harness.contracts import RetrievalQuery
from app.knowledge.chunks import to_embed
from app.knowledge.contradictions import contradict
from app.knowledge.keywords import KeywordIndex, language_of
from app.ports import CoveredAct, Embedder, SearchUnavailable
from app.schemas.base import Language
from app.schemas.legal import ActStatus, EditionRef, Evidence, SearchHit

KEYWORD_WEIGHT = 0.4  # docs/architecture.md, section 8, has the measurements
_KEPT = 4  # keyword indexes in memory: two languages today and two on another date

Place = tuple[str, str]  # act and article number: the same in both languages


@dataclass(frozen=True)
class StoredPassage:
    place: Place
    title: str
    text: str


@dataclass(frozen=True)
class _Words:
    """The keyword index of one language for one date."""

    places: tuple[Place, ...]
    index: KeywordIndex


@dataclass(frozen=True)
class _Match:
    """The best passage of an article in one language."""

    similarity: float
    edition_id: UUID
    position: int


class PostgresLawIndex:
    """Implements ``LawIndex``."""

    def __init__(
        self, sessions: Sessions, embedder: Callable[[], Embedder], keyword_weight: float = KEYWORD_WEIGHT
    ) -> None:
        """``embedder`` is called at every search, so the model files can also arrive later."""
        self._sessions = sessions
        self._embedder = embedder
        self._keyword_weight = keyword_weight
        self._words: OrderedDict[tuple[UUID, ...], _Words] = OrderedDict()
        self._building = asyncio.Lock()

    async def acts(self, language: Language) -> Sequence[CoveredAct]:
        """Titles are in Russian if there is no text in that language."""
        wanted = language if language.quotable else Language.RU
        async with transaction(self._sessions) as session:
            rows = await session.execute(
                select(LawEdition.act_id, LawEdition.title)
                .ext(distinct_on(LawEdition.act_id))
                .where(LawEdition.active, LawEdition.language == wanted)
                .order_by(LawEdition.act_id, LawEdition.edition_date.desc())
            )
            return [CoveredAct(act_id=act_id, title=title) for act_id, title in rows]

    async def article(self, act_id: str, article: str, language: Language, as_of: date) -> Evidence | None:
        async with transaction(self._sessions) as session:
            editions = await _editions(session, as_of)
            edition = editions.get((act_id, language))
            if edition is None:
                return None
            found = await _evidence(session, [(edition, article)])
            return found.get((edition, article))

    async def search(self, query: RetrievalQuery) -> Sequence[SearchHit]:
        embedder = self._embedder()
        [vector] = await asyncio.to_thread(embedder.embed_queries, [query.text])
        async with transaction(self._sessions) as session:
            editions = await _editions(session, query.as_of)
            searched = [
                edition for (act_id, _), edition in editions.items() if query.act_id in (None, act_id)
            ]
            matches = await _by_meaning(session, searched, vector, embedder.model_id)
            if not matches:
                if query.act_id is None:
                    raise SearchUnavailable("there is no legislation with vectors of this model")
                return ()
            places = list(matches)
            meaning = np.array([_mean(matches[place].values()) for place in places], dtype=np.float32)
            score = _scaled(meaning)
            language = language_of(query.text)
            if language is not Language.EN and self._keyword_weight:
                in_language = tuple(
                    sorted(edition for (_, of_text), edition in editions.items() if of_text is language)
                )
                words = await self._by_words(session, in_language, query.text)
                covered = np.array([words.get(place, 0.0) for place in places], dtype=np.float32)
                score += self._keyword_weight * covered
            best = [places[index] for index in np.argsort(-score, kind="stable")[: query.limit]]
            return await _hits(session, best, matches, query.languages)

    async def passages(self, language: Language, as_of: date) -> list[StoredPassage]:
        """Everything that a search in this language can find on this date."""
        async with transaction(self._sessions) as session:
            editions = await _editions(session, as_of)
            wanted = tuple(sorted(item for (_, of_text), item in editions.items() if of_text is language))
            return await _all_passages(session, wanted)

    async def _by_words(
        self, session: AsyncSession, editions: tuple[UUID, ...], text: str
    ) -> Mapping[Place, float]:
        words = await self._words_of(session, editions)
        scores = words.index.scores(text)
        found: dict[Place, float] = {}
        for index in np.flatnonzero(scores):
            place = words.places[index]
            found[place] = max(found.get(place, 0.0), float(scores[index]))
        return found

    async def _words_of(self, session: AsyncSession, editions: tuple[UUID, ...]) -> _Words:
        """Editions never change, so an index stays right for as long as these are the current ones."""
        async with self._building:
            if editions not in self._words:
                stored = await _all_passages(session, editions)
                texts = [to_embed(item.title, item.text) for item in stored]
                index = await asyncio.to_thread(KeywordIndex, texts)
                self._words[editions] = _Words(tuple(item.place for item in stored), index)
                if len(self._words) > _KEPT:
                    self._words.popitem(last=False)
            self._words.move_to_end(editions)
            return self._words[editions]


async def _editions(session: AsyncSession, as_of: date) -> dict[tuple[str, Language], UUID]:
    """One edition of every act in each language: the one for the date, or else the oldest we have."""
    in_time = LawEdition.edition_date <= as_of
    rows = await session.execute(
        select(LawEdition.act_id, LawEdition.language, LawEdition.id)
        .ext(distinct_on(LawEdition.act_id, LawEdition.language))
        .where(LawEdition.active)
        .order_by(
            LawEdition.act_id,
            LawEdition.language,
            in_time.desc(),
            case((in_time, LawEdition.edition_date)).desc(),
            LawEdition.edition_date,
        )
    )
    return {(act_id, Language(language)): edition_id for act_id, language, edition_id in rows}


async def _all_passages(session: AsyncSession, editions: Sequence[UUID]) -> list[StoredPassage]:
    rows = await session.execute(
        select(LawEdition.act_id, LawEditionArticle.number, LawArticle.title, LawPassage.text)
        .join(LawEditionArticle, LawEditionArticle.edition_id == LawEdition.id)
        .join(LawArticle, LawArticle.id == LawEditionArticle.article_id)
        .join(LawPassage, LawPassage.article_id == LawArticle.id)
        .where(LawEdition.id.in_(editions))
        .order_by(LawEdition.act_id, LawEditionArticle.number, LawPassage.position)
    )
    return [StoredPassage((act_id, number), title, text) for act_id, number, title, text in rows]


async def _by_meaning(
    session: AsyncSession, editions: Sequence[UUID], vector: Sequence[float], model_id: str
) -> Mapping[Place, Mapping[Language, _Match]]:
    """The best passage of every article in each language. A few thousand rows, so no index is needed."""
    distance = LawPassage.vector.cosine_distance(vector)
    rows = await session.execute(
        select(
            LawEdition.act_id,
            LawEdition.language,
            LawEdition.id,
            LawEditionArticle.number,
            LawPassage.position,
            distance,
        )
        .join(LawEditionArticle, LawEditionArticle.edition_id == LawEdition.id)
        .join(LawPassage, LawPassage.article_id == LawEditionArticle.article_id)
        .where(LawEdition.id.in_(editions), LawPassage.model == model_id)
    )
    found: dict[Place, dict[Language, _Match]] = defaultdict(dict)
    for act_id, language, edition_id, number, position, away in rows:
        article, match = found[act_id, number], _Match(1 - away, edition_id, position)
        known = article.get(Language(language))
        if known is None or match.similarity > known.similarity:
            article[Language(language)] = match
    return found


async def _hits(
    session: AsyncSession,
    places: Sequence[Place],
    matches: Mapping[Place, Mapping[Language, _Match]],
    languages: Sequence[Language],
) -> list[SearchHit]:
    wanted = [
        (match, number)
        for act_id, number in places
        for language in dict.fromkeys(languages)
        if (match := matches[act_id, number].get(language))
    ]
    keys = [(match.edition_id, number) for match, number in wanted]
    evidence = await _evidence(session, keys)
    passages = await _passages(session, keys)
    hits = []
    for (match, _), key in zip(wanted, keys, strict=True):
        parts = passages[key]
        passage = parts[match.position] if len(parts) > 1 else None
        hits.append(SearchHit(evidence=evidence[key], passage=passage))
    return hits


async def _passages(
    session: AsyncSession, keys: Iterable[tuple[UUID, str]]
) -> dict[tuple[UUID, str], dict[int, str]]:
    rows = await session.execute(
        select(LawEditionArticle.edition_id, LawEditionArticle.number, LawPassage.position, LawPassage.text)
        .join(LawPassage, LawPassage.article_id == LawEditionArticle.article_id)
        .where(tuple_(LawEditionArticle.edition_id, LawEditionArticle.number).in_(list(keys)))
    )
    found: dict[tuple[UUID, str], dict[int, str]] = defaultdict(dict)
    for edition_id, number, position, text in rows:
        found[edition_id, number][position] = text
    return found


async def _evidence(
    session: AsyncSession, keys: Iterable[tuple[UUID, str]]
) -> dict[tuple[UUID, str], Evidence]:
    """Articles by edition and number, each compared with the text of the same date in the other language."""
    other, place_there, article_there = aliased(LawEdition), aliased(LawEditionArticle), aliased(LawArticle)
    same_date = and_(
        other.active,
        other.act_id == LawEdition.act_id,
        other.edition_date == LawEdition.edition_date,
        other.language != LawEdition.language,
    )
    same_number = and_(place_there.edition_id == other.id, place_there.number == LawEditionArticle.number)
    rows = await session.execute(
        select(LawEdition, LawEditionArticle, LawArticle, article_there.text)
        .join(LawEditionArticle, LawEditionArticle.edition_id == LawEdition.id)
        .join(LawArticle, LawArticle.id == LawEditionArticle.article_id)
        .outerjoin(other, same_date)
        .outerjoin(place_there, same_number)
        .outerjoin(article_there, article_there.id == place_there.article_id)
        .where(tuple_(LawEditionArticle.edition_id, LawEditionArticle.number).in_(list(keys)))
    )
    return {
        (edition.id, place.number): _as_evidence(edition, place, article, text_there)
        for edition, place, article, text_there in rows
    }


def _as_evidence(
    edition: LawEdition, place: LawEditionArticle, article: LawArticle, text_there: str | None
) -> Evidence:
    reference = EditionRef(
        act_id=edition.act_id,
        language=Language(edition.language),
        edition_date=edition.edition_date,
        content_sha256=edition.content_sha256,
    )
    return Evidence(
        # The last part comes from the words themselves: another reading of the same page is other evidence.
        evidence_id=(
            f"{edition.act_id}:{place.number}:{edition.language}:{edition.edition_date}:{article.id[:8]}"
        ),
        edition=reference,
        act_title=edition.title,
        act_type=edition.act_type,
        act_number=edition.act_number,
        adoption_date=edition.adoption_date,
        effective_date=edition.applies_since,
        headings=tuple(place.headings),
        article=place.number,
        article_title=article.title,
        text=article.text,
        source_url=f"{edition.source_url}#{place.anchor}" if place.anchor else edition.source_url,
        retrieved_at=edition.retrieved_at,
        status=ActStatus(edition.status),
        status_checked_at=edition.status_checked_at,
        out_of_force_since=edition.out_of_force_since,
        next_edition_date=edition.next_edition_date,
        notices=tuple(place.notices),
        conflicting_record=place.conflicting
        or (text_there is not None and contradict(article.text, text_there)),
    )


def _mean(matches: Iterable[_Match]) -> float:
    found = [match.similarity for match in matches]
    return sum(found) / len(found)


def _scaled(scores: NDArray[np.float32]) -> NDArray[np.float32]:
    """From 0 for the worst to 1 for the best: similarities of one model lie close together."""
    low, high = scores.min(), scores.max()
    if high <= low:
        return np.zeros_like(scores)
    scaled: NDArray[np.float32] = (scores - low) / (high - low)
    return scaled
