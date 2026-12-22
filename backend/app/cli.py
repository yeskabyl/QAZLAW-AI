"""Commands for the person who runs the platform: ``python -m app.cli --help``."""

import argparse
import asyncio
import sys
from collections.abc import Sequence

from app.adapters.embedder import ModelMissing, download_model
from app.core.container import open_container
from app.core.settings import load_settings
from app.database.law import PostgresLibrary
from app.knowledge.acts import ACTS, Act
from app.knowledge.library import ImportResult, Outcome
from app.ports import SourceUnavailable, StoreUnavailable
from app.services.laws import AlreadyImporting, open_importer


def _line(result: ImportResult) -> str:
    text = (
        f"{result.act_id} {result.language} {result.edition_date or ''!s:<10} {result.outcome:<11} "
        f"{result.articles:>4} articles, {result.new_articles} new"
    )
    return "\n".join(
        [
            text,
            *(f"    problem: {item}" for item in result.problems),
            *(f"    look at: {item}" for item in result.warnings),
        ]
    )


async def import_laws(acts: Sequence[Act], history: bool) -> int:
    failed = 0
    async with open_container(load_settings()) as container, open_importer(container) as importer:
        for act in acts:
            results = await importer.update(act)
            if history:
                results += await importer.import_history(act)
            for result in results:
                print(_line(result), flush=True)
                failed += result.outcome in (Outcome.REFUSED, Outcome.UNAVAILABLE)
    return failed


async def show_laws() -> int:
    async with open_container(load_settings()) as container:
        rows = await PostgresLibrary(container.sessions).last_reports()
    for row in rows:
        checked = f"checked {row.at:%Y-%m-%d %H:%M}"
        print(f"{row.act_id} {row.language} {row.edition_date} {row.outcome:<11} {checked}")
        for item in (*row.problems, *row.warnings):
            print(f"    {item}")
    if not rows:
        print("There is no legislation yet. Start with: python -m app.cli import-laws")
    return 0


def _arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="python -m app.cli")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("download-model", help="fetch the embedding model (590 MB)")
    laws = commands.add_parser("import-laws", help="import the acts, or bring them up to date")
    laws.add_argument("acts", nargs="*", metavar="ACT_ID", help="only these acts, for example K1500000414")
    laws.add_argument("--no-history", action="store_true", help="only the current editions")
    commands.add_parser("laws", help="show what we have and what the last import said")
    return parser.parse_args()


def main() -> int:
    arguments = _arguments()
    try:
        match arguments.command:
            case "download-model":
                download_model(load_settings().embedding_dir)
                return 0
            case "import-laws":
                known = {act.act_id: act for act in ACTS}
                if unknown := [name for name in arguments.acts if name not in known]:
                    print(f"Not in our list: {', '.join(unknown)}", file=sys.stderr)
                    return 2
                chosen = [known[name] for name in arguments.acts] or list(ACTS)
                return 1 if asyncio.run(import_laws(chosen, not arguments.no_history)) else 0
            case _:
                return asyncio.run(show_laws())
    except ModelMissing as error:
        print(f"{error}\nStart with: python -m app.cli download-model", file=sys.stderr)
    except AlreadyImporting:
        print("Another import is running.", file=sys.stderr)
    except (SourceUnavailable, StoreUnavailable) as error:
        print(f"{type(error).__name__}: {error}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
