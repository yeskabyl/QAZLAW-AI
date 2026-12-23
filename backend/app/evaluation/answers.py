"""Metrics 9 and 10: whole tasks, from the request to the report, on the real legislation.

Without a language model the platform promises less: the closest articles for a question, and for each clause
of a contract. This is what is measured here. ``with_model.py`` measures the rest.
"""

import asyncio
from collections import defaultdict
from collections.abc import Mapping, Sequence
from datetime import date
from pathlib import Path

import yaml

from app.database.law_index import Place
from app.evaluation.layouts import Sample
from app.evaluation.memory import Bench, DoneTask
from app.evaluation.results import Origin, Result, share_of
from app.evaluation.search import NAMES, SearchCase, place_of
from app.ports import LawIndex
from app.schemas.base import Language
from app.schemas.report import SectionKind
from app.schemas.state import TaskRequest

LANGUAGES = "9. Multilingual response quality"
WHOLE_TASKS = "10. End-to-end task success"
_AT_ONCE = 4

# By contract, then by the number of the clause.
type ClauseArticles = Mapping[str, Mapping[str, frozenset[Place]]]


def read_clauses(file: Path) -> ClauseArticles:
    found = yaml.safe_load(file.read_text(encoding="utf-8"))
    return {
        contract: {number: frozenset(map(place_of, articles)) for number, articles in clauses.items()}
        for contract, clauses in found.items()
    }


def articles_shown(done: DoneTask, clause_id: str | None = None) -> set[Place]:
    """The articles that the reader gets, in the whole report or for one clause."""
    blocks = [
        block
        for section in done.report.sections
        if section.kind is SectionKind.SOURCES
        for block in section.blocks
        if clause_id is None or clause_id in block.clause_ids
    ]
    listed = [done.state.evidence[key] for block in blocks for key in block.evidence_ids]
    return {(item.edition.act_id, item.article) for item in listed}


async def measure_questions(law: LawIndex, questions: Sequence[SearchCase], as_of: date) -> list[Result]:
    bench, room = Bench(law), asyncio.Semaphore(_AT_ONCE)

    async def answered(case: SearchCase) -> bool:
        async with room:
            done = await bench.run(TaskRequest(text=case.text, reply_language=case.language, as_of=as_of))
        return bool(articles_shown(done) & case.articles)

    hits = await asyncio.gather(*map(answered, questions))
    by_language: dict[Language, list[bool]] = defaultdict(list)
    by_question: dict[frozenset[Place], list[bool]] = defaultdict(list)
    for case, hit in zip(questions, hits, strict=True):
        by_language[case.language].append(hit)
        by_question[case.articles].append(hit)
    results = [
        _result(
            WHOLE_TASKS,
            f"question in {NAMES[language]}, no language model: the report shows a right article",
            found,
            target=0.9,
        )
        for language, found in by_language.items()
    ]
    everywhere = [all(found) for found in by_question.values()]
    what = "the same question in three languages: each report shows a right article"
    return [_result(LANGUAGES, what, everywhere, target=0.8), *results]


async def measure_contract_tasks(
    law: LawIndex, samples: Sequence[Sample], expected: ClauseArticles, as_of: date
) -> list[Result]:
    bench = Bench(law, samples)
    listed: list[bool] = []
    right: list[bool] = []
    for sample in samples:
        request = TaskRequest(
            text="Проверьте договор.",
            reply_language=Language.RU,
            as_of=as_of,
            document_ids=(sample.name,),
        )
        done = await bench.run(request)
        contract = await bench.contracts.parse(sample.name)
        numbered = [item for item in contract.clauses if item.number] or contract.clauses
        articles = expected.get(sample.name, {})
        for clause in numbered:
            shown = articles_shown(done, clause.clause_id)
            listed.append(bool(shown))
            if (belongs := articles.get(clause.number or "")) is not None:
                right.append(bool(shown & belongs))
    return [
        _result(WHOLE_TASKS, "contract, no language model: a clause is in the report", listed, target=1),
        _result(WHOLE_TASKS, "contract, no language model: a right article stands with the clause", right),
    ]


def _result(metric: str, what: str, hits: Sequence[bool], target: float | None = None) -> Result:
    count, share = share_of(hits)
    return Result(metric=metric, what=what, origin=Origin.AI, count=count, share=share, target=target)
