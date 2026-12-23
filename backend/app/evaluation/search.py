"""Metric 1, retrieval accuracy: how often is the right article among the first results?

Three kinds of queries, because a method can win on one kind and lose on another:

- everyday questions, written by hand (``datasets/evaluation/retrieval.yaml``);
- titles of articles;
- fragments: a word that only one passage contains, and a number with three words on each side.

Titles and fragments are drawn from our copy of the law with a fixed seed. Every query runs twice, with and
without the keyword part, because the keywords have to earn their place.
"""

import asyncio
import random
import re
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import yaml

from app.database.law_index import Place, PostgresLawIndex, StoredPassage
from app.evaluation.results import Origin, Result, share_of
from app.harness.contracts import RetrievalQuery
from app.ports import Embedder
from app.schemas.base import Language

_FIRST = 5
_TITLES = 200  # per language
_FRAGMENTS = 100
_AT_ONCE = 4

_LONG_WORD = re.compile(r"[а-яёәғқңөұүһі]{8,}")
_NUMBER = re.compile(r"\d{2,}[%,.]?")
NAMES = {Language.RU: "Russian", Language.KZ: "Kazakh", Language.EN: "English"}


@dataclass(frozen=True)
class SearchCase:
    kind: str
    language: Language
    text: str
    articles: frozenset[Place]  # finding one of them is enough


class RememberingEmbedder:
    """Every query runs through both variants, but the model has to read it only once."""

    def __init__(self, embedder: Embedder) -> None:
        self._embedder = embedder
        self._known: dict[str, Sequence[float]] = {}

    @property
    def model_id(self) -> str:
        return self._embedder.model_id

    def embed_passages(self, texts: Sequence[str]) -> Sequence[Sequence[float]]:
        return self._embedder.embed_passages(texts)

    def embed_queries(self, texts: Sequence[str]) -> Sequence[Sequence[float]]:
        if new := [text for text in dict.fromkeys(texts) if text not in self._known]:
            self._known |= dict(zip(new, self._embedder.embed_queries(new), strict=True))
        return [self._known[text] for text in texts]


def read_questions(file: Path) -> list[SearchCase]:
    cases = yaml.safe_load(file.read_text(encoding="utf-8"))
    return [
        SearchCase("everyday question", language, case[language], frozenset(map(place_of, case["articles"])))
        for case in cases
        for language in Language
    ]


def place_of(reference: str) -> Place:
    act_id, number = reference.split(":")
    return act_id, number


def draw_cases(passages: Sequence[StoredPassage], language: Language, seed: int = 1) -> list[SearchCase]:
    chance = random.Random(seed)
    titled: dict[str, set[Place]] = defaultdict(set)
    holding: dict[str, set[int]] = defaultdict(set)
    around_numbers: list[tuple[str, Place]] = []
    for position, item in enumerate(passages):
        if item.title:
            titled[item.title].add(item.place)
        for word in _LONG_WORD.findall(item.text.lower()):
            holding[word].add(position)
        words = item.text.split()
        around_numbers += [
            (" ".join(words[index - 3 : index + 4]), item.place)
            for index in range(3, len(words) - 3)
            if _NUMBER.fullmatch(words[index])
        ]
    rare = sorted((word, passages[min(where)].place) for word, where in holding.items() if len(where) == 1)

    def draw(kind: str, found: Sequence[tuple[str, Iterable[Place]]], count: int) -> list[SearchCase]:
        chosen = chance.sample(found, min(count, len(found)))
        return [SearchCase(kind, language, text, frozenset(places)) for text, places in chosen]

    return [
        *draw("title", sorted(titled.items()), _TITLES),
        *draw("rare word", [(word, [place]) for word, place in rare], _FRAGMENTS),
        *draw("words around a number", [(text, [place]) for text, place in around_numbers], _FRAGMENTS),
    ]


async def ranks(law: PostgresLawIndex, cases: Sequence[SearchCase], as_of: date) -> list[int | None]:
    """Where the first right article stands, from 1. ``None``: not among the first five."""
    room = asyncio.Semaphore(_AT_ONCE)

    async def rank(case: SearchCase) -> int | None:
        async with room:
            query = RetrievalQuery(text=case.text, as_of=as_of, languages=(Language.RU,), limit=_FIRST)
            hits = await law.search(query)
        found = [(hit.evidence.edition.act_id, hit.evidence.article) for hit in hits]
        return next((place for place, article in enumerate(found, 1) if article in case.articles), None)

    return list(await asyncio.gather(*map(rank, cases)))


def by_group(
    cases: Sequence[SearchCase], found: Sequence[int | None]
) -> Mapping[tuple[str, Language], list[int | None]]:
    groups: dict[tuple[str, Language], list[int | None]] = defaultdict(list)
    for case, rank in zip(cases, found, strict=True):
        groups[case.kind, case.language].append(rank)
    return groups


async def measure_search(
    law: PostgresLawIndex, vectors_only: PostgresLawIndex, questions: Path, as_of: date
) -> list[Result]:
    cases = read_questions(questions)
    for language in (Language.RU, Language.KZ):
        cases += draw_cases(await law.passages(language, as_of), language)
    full = by_group(cases, await ranks(law, cases, as_of))
    plain = by_group(cases, await ranks(vectors_only, cases, as_of))
    results = []
    for (kind, language), found in full.items():
        count, first = share_of(rank == 1 for rank in found)
        _, among_five = share_of(rank is not None for rank in found)
        _, without_words = share_of(rank is not None for rank in plain[kind, language])
        name = f"{kind}, {NAMES[language]}"
        origin = Origin.AI if kind == "everyday question" else Origin.LAW
        common = {"metric": "1. Retrieval accuracy", "origin": origin, "count": count}
        results += [
            Result(what=f"{name}: right article first", share=first, **common),
            Result(
                what=f"{name}: right article in the first five (vectors alone: {without_words:.1%})",
                share=among_five,
                target=0.9 if kind == "title" else without_words,
                **common,
            ),
        ]
    return results
