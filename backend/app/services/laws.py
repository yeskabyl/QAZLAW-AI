"""Importing the legislation and keeping it fresh. Used by the command line and by the worker."""

import asyncio
import logging
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta

from app.adapters.adilet import open_adilet
from app.adapters.embedder import shared_embedder
from app.core.container import Container
from app.database.law import PostgresLibrary
from app.knowledge.acts import ACTS, Act
from app.knowledge.importer import Importer
from app.knowledge.library import ImportResult, Outcome

log = logging.getLogger(__name__)

_LOOK_AGAIN_S = 600
_OUR_ACTS = frozenset(act.act_id for act in ACTS)


class AlreadyImporting(Exception):
    """Another process is importing right now."""


@asynccontextmanager
async def open_importer(container: Container) -> AsyncIterator[Importer]:
    settings = container.settings
    embedder = shared_embedder(settings.embedding_dir)
    library = PostgresLibrary(container.sessions)
    async with library.exclusive() as allowed:
        if not allowed:
            raise AlreadyImporting
        async with open_adilet(settings.user_agent) as source:
            yield Importer(source, library, embedder)


async def refresh(importer: Importer, acts: Sequence[Act] = ACTS) -> list[ImportResult]:
    """Ask the source whether our editions are still the current ones, and import the new ones."""
    results: list[ImportResult] = []
    for act in acts:
        for result in await importer.update(act):
            results.append(result)
            failed = result.outcome in (Outcome.REFUSED, Outcome.UNAVAILABLE)
            log.log(
                logging.WARNING if failed else logging.INFO,
                "law_checked",
                extra={
                    "act_id": result.act_id,
                    "language": result.language,
                    "outcome": result.outcome,
                    "edition_date": str(result.edition_date),
                    "count": result.new_articles,
                },
            )
    return results


async def keep_fresh(container: Container) -> None:
    """Runs in the worker for as long as it lives. The first import is started by a person."""
    hours = container.settings.law_refresh_hours
    library = PostgresLibrary(container.sessions)
    while hours:
        try:
            checked = [row.at for row in await library.last_reports() if row.act_id in _OUR_ACTS]
            if checked and min(checked) + timedelta(hours=hours) <= datetime.now(UTC):
                async with open_importer(container) as importer:
                    await refresh(importer)
        except AlreadyImporting:
            pass
        except Exception as error:  # the edge of a job: a failed check must not stop the worker
            log.error("law_refresh_failed", extra={"failure": type(error).__name__})
        await asyncio.sleep(_LOOK_AGAIN_S)
