"""Measures the platform on this computer: ``python -m app.evaluation --help``.

Needs the imported legislation and the embedding model. The measurement ``model`` also needs an API key and a
limit on the money that it may spend. Without them its rows say that they were not measured.
"""

import argparse
import asyncio
import json
import sys
import time
from collections.abc import Awaitable, Callable, Mapping, Sequence
from datetime import UTC, date, datetime
from functools import partial
from pathlib import Path

from app.adapters.adilet import open_adilet
from app.adapters.claude import ClaudeClient
from app.adapters.embedder import ModelMissing, shared_embedder
from app.core.container import Container, open_container
from app.core.settings import load_settings
from app.database.law import PostgresLibrary
from app.database.law_index import PostgresLawIndex
from app.evaluation.adversarial import measure_adversarial, read_marks
from app.evaluation.answers import measure_contract_tasks, measure_questions, read_clauses
from app.evaluation.citations import measure_citations
from app.evaluation.contracts import measure_contracts
from app.evaluation.freshness import measure_freshness
from app.evaluation.layouts import load_samples
from app.evaluation.money import PRICES, Purse
from app.evaluation.results import Result, as_table
from app.evaluation.search import RememberingEmbedder, measure_search, read_questions
from app.evaluation.tools import measure_tools
from app.evaluation.with_model import Lab, measure_with_model, not_measured
from app.ports import StoreUnavailable
from app.schemas.base import KAZAKHSTAN, Language
from app.services.assistant import open_law_index, specialists

DATASETS = Path(__file__).parents[3] / "datasets"
DATA = DATASETS / "evaluation"
_EARLIER = date(2024, 2, 1)  # we have editions of the Civil and Labour Codes for this day

type Measurement = Callable[[Container, PostgresLawIndex, date], Awaitable[Sequence[Result]]]


async def _search(container: Container, _: PostgresLawIndex, today: date) -> Sequence[Result]:
    embedder = RememberingEmbedder(shared_embedder(container.settings.embedding_dir))
    law = PostgresLawIndex(container.sessions, lambda: embedder)
    vectors_only = PostgresLawIndex(container.sessions, lambda: embedder, keyword_weight=0)
    return await measure_search(law, vectors_only, DATA / "retrieval.yaml", today)


async def _citations(_: Container, law: PostgresLawIndex, today: date) -> Sequence[Result]:
    return await measure_citations(law, today, _EARLIER)


async def _freshness(container: Container, _: PostgresLawIndex, today: date) -> Sequence[Result]:
    user_agent = container.settings.user_agent
    library = PostgresLibrary(container.sessions)
    return await measure_freshness(library, lambda: open_adilet(user_agent), datetime.now(UTC))


async def _tools(_: Container, law: PostgresLawIndex, today: date) -> Sequence[Result]:
    return await measure_tools(law, read_questions(DATA / "retrieval.yaml"), today)


async def _answers(_: Container, law: PostgresLawIndex, today: date) -> Sequence[Result]:
    samples = load_samples(DATASETS / "contracts")
    return [
        *await measure_questions(law, read_questions(DATA / "retrieval.yaml"), today),
        *await measure_contract_tasks(law, samples, read_clauses(DATA / "clauses.yaml"), today),
    ]


async def _adversarial(_: Container, law: PostgresLawIndex, today: date) -> Sequence[Result]:
    return await measure_adversarial(law, DATASETS / "adversarial", await _passages(law, today), today)


async def _contracts(_: Container, law: PostgresLawIndex, today: date) -> Sequence[Result]:
    return await asyncio.to_thread(measure_contracts, DATASETS, await _passages(law, today))


async def _model(
    spend: float | None, reports: Path | None, container: Container, law: PostgresLawIndex, today: date
) -> Sequence[Result]:
    settings = container.settings
    if settings.anthropic_api_key is None:
        return not_measured("a Claude API key")
    if spend is None:
        return not_measured("a limit on the money, --spend")
    if (price := PRICES.get(settings.model_name)) is None:
        return not_measured(f"the price of {settings.model_name} in app/evaluation/money.py")
    if reports:
        reports.mkdir(parents=True, exist_ok=True)
    purse, model = Purse(spend, price), ClaudeClient(settings.anthropic_api_key)
    folder = DATASETS / "adversarial" / "contracts"
    try:
        return await measure_with_model(
            Lab(law, specialists(law, model, settings.model_name), purse, today, reports),
            law,
            DATA,
            read_questions(DATA / "retrieval.yaml"),
            [*load_samples(DATASETS / "contracts"), *load_samples(folder)],
            read_marks(folder),
        )
    finally:
        await model.close()
        print(f"model: ${purse.spent:.2f} of ${spend:.2f}", file=sys.stderr, flush=True)


async def _passages(law: PostgresLawIndex, today: date) -> list[str]:
    return [
        item.text for language in (Language.RU, Language.KZ) for item in await law.passages(language, today)
    ]


MEASUREMENTS: Mapping[str, Measurement] = {
    "search": _search,
    "citations": _citations,
    "freshness": _freshness,
    "contracts": _contracts,
    "tools": _tools,
    "answers": _answers,
    "adversarial": _adversarial,
}


async def measure(measurements: Mapping[str, Measurement], today: date) -> list[Result]:
    results: list[Result] = []
    async with open_container(load_settings()) as container:
        law = open_law_index(container)
        for name, measurement in measurements.items():
            started = time.perf_counter()
            results += await measurement(container, law, today)
            print(f"{name}: {time.perf_counter() - started:.0f} s", file=sys.stderr, flush=True)
    return results


def main() -> int:
    parser = argparse.ArgumentParser(prog="python -m app.evaluation")
    names = ", ".join([*MEASUREMENTS, "model"])
    parser.add_argument("names", nargs="*", metavar="NAME", help=f"only these: {names}")
    parser.add_argument("--json", type=Path, help="also write the results to this file")
    parser.add_argument("--spend", type=float, metavar="USD", help="what 'model' may cost at most")
    parser.add_argument("--reports", type=Path, metavar="FOLDER", help="where 'model' puts its reports")
    arguments = parser.parse_args()
    model: Measurement = partial(_model, arguments.spend, arguments.reports)
    everything = {**MEASUREMENTS, "model": model}
    if unknown := [name for name in arguments.names if name not in everything]:
        print(f"Unknown: {', '.join(unknown)}", file=sys.stderr)
        return 2
    chosen = {name: everything[name] for name in arguments.names or everything}
    try:
        results = asyncio.run(measure(chosen, datetime.now(KAZAKHSTAN).date()))
    except (ModelMissing, StoreUnavailable) as error:
        print(f"{type(error).__name__}: {error}", file=sys.stderr)
        return 1
    print(as_table(results))
    if arguments.json:
        rows = [item.model_dump(mode="json") for item in results]
        arguments.json.write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    return 1 if any(item.verdict == "MISSED" for item in results) else 0


if __name__ == "__main__":
    sys.exit(main())
