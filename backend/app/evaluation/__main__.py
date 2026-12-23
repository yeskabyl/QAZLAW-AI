"""Measures the platform on this computer: ``python -m app.evaluation --help``.

Needs the imported legislation and the embedding model. What needs a language model is listed as not measured
if there is no API key.
"""

import argparse
import asyncio
import json
import sys
import time
from collections.abc import Awaitable, Callable, Mapping, Sequence
from datetime import date
from pathlib import Path

from app.adapters.embedder import ModelMissing, OnnxEmbedder
from app.core.container import Container, open_container
from app.core.settings import load_settings
from app.database.law_index import PostgresLawIndex
from app.evaluation.citations import measure_citations
from app.evaluation.contracts import measure_contracts
from app.evaluation.results import Result, as_table
from app.evaluation.search import RememberingEmbedder, measure_search
from app.ports import StoreUnavailable
from app.schemas.base import Language

DATASETS = Path(__file__).parents[3] / "datasets"
DATA = DATASETS / "evaluation"
_EARLIER = date(2024, 2, 1)  # we have editions of the Civil and Labour Codes for this day

type Measurement = Callable[[Container, date], Awaitable[Sequence[Result]]]


async def _search(container: Container, today: date) -> Sequence[Result]:
    embedder = RememberingEmbedder(OnnxEmbedder(container.settings.embedding_dir))
    law = PostgresLawIndex(container.sessions, lambda: embedder)
    vectors_only = PostgresLawIndex(container.sessions, lambda: embedder, keyword_weight=0)
    return await measure_search(law, vectors_only, DATA / "retrieval.yaml", today)


async def _citations(container: Container, today: date) -> Sequence[Result]:
    embedder = OnnxEmbedder(container.settings.embedding_dir)
    return await measure_citations(PostgresLawIndex(container.sessions, lambda: embedder), today, _EARLIER)


async def _contracts(container: Container, today: date) -> Sequence[Result]:
    embedder = OnnxEmbedder(container.settings.embedding_dir)
    law = PostgresLawIndex(container.sessions, lambda: embedder)
    passages = [
        item.text for language in (Language.RU, Language.KZ) for item in await law.passages(language, today)
    ]
    return await asyncio.to_thread(measure_contracts, DATASETS, passages)


MEASUREMENTS: Mapping[str, Measurement] = {
    "search": _search,
    "citations": _citations,
    "contracts": _contracts,
}


async def measure(names: Sequence[str], today: date) -> list[Result]:
    results: list[Result] = []
    async with open_container(load_settings()) as container:
        for name in names:
            started = time.perf_counter()
            results += await MEASUREMENTS[name](container, today)
            print(f"{name}: {time.perf_counter() - started:.0f} s", file=sys.stderr, flush=True)
    return results


def main() -> int:
    parser = argparse.ArgumentParser(prog="python -m app.evaluation")
    parser.add_argument("names", nargs="*", metavar="NAME", help=f"only these: {', '.join(MEASUREMENTS)}")
    parser.add_argument("--json", type=Path, help="also write the results to this file")
    arguments = parser.parse_args()
    if unknown := [name for name in arguments.names if name not in MEASUREMENTS]:
        print(f"Unknown: {', '.join(unknown)}", file=sys.stderr)
        return 2
    try:
        results = asyncio.run(measure(arguments.names or list(MEASUREMENTS), date.today()))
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
