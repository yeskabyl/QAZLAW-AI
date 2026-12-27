"""The daily check in the worker, and the commands. The source is played, the database is real."""

import asyncio
import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy import update

from app import cli
from app.core.container import Container
from app.database.law import PostgresLibrary
from app.database.models import LawImport
from app.knowledge.acts import ACTS, Act
from app.knowledge.importer import Importer
from app.knowledge.library import ImportResult, Outcome
from app.schemas.base import Language
from app.services import laws

pytestmark = pytest.mark.asyncio(loop_scope="session")

HOUR = timedelta(hours=1)


class PlayedImporter(Importer):
    """Answers every question with the same outcome, or fails."""

    def __init__(self, outcome: Outcome | Exception) -> None:
        self.outcome = outcome
        self.asked: list[str] = []

    async def update(self, act: Act) -> list[ImportResult]:
        self.asked.append(act.act_id)
        if isinstance(self.outcome, Exception):
            raise self.outcome
        problems = ("article 2 is missing",) if self.outcome is Outcome.REFUSED else ()
        return [ImportResult(act.act_id, Language.RU, self.outcome, date(2026, 1, 1), 3, 0, problems)]

    async def import_history(self, act: Act) -> list[ImportResult]:
        self.asked.append(f"old {act.act_id}")
        return []


def play(monkeypatch: pytest.MonkeyPatch, importer: PlayedImporter, module: object) -> None:
    @asynccontextmanager
    async def opened(_: Container) -> AsyncIterator[Importer]:
        yield importer

    monkeypatch.setattr(module, "open_importer", opened)


async def reported(container: Container, age: timedelta, act_id: str = ACTS[0].act_id) -> None:
    """The last import was that long ago."""
    await PostgresLibrary(container.sessions).report(
        ImportResult(act_id, Language.RU, Outcome.IMPORTED, date(2026, 1, 1))
    )
    async with container.sessions.begin() as session:
        await session.execute(update(LawImport).values(at=datetime.now(UTC) - age))


async def run_for_a_moment(container: Container, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(laws, "_LOOK_AGAIN_S", 0.05)
    job = asyncio.create_task(laws.keep_fresh(container))
    await asyncio.sleep(0.4)
    assert not job.done()  # whatever happened, the job goes on
    job.cancel()


@pytest.mark.parametrize(("age", "asks"), [(None, False), (23 * HOUR, False), (25 * HOUR, True)])
async def test_the_source_is_asked_once_a_day_after_the_first_import(
    container: Container, monkeypatch: pytest.MonkeyPatch, age: timedelta | None, asks: bool
) -> None:
    importer = PlayedImporter(Outcome.UNCHANGED)
    play(monkeypatch, importer, laws)
    if age is not None:
        await reported(container, age)
    await run_for_a_moment(container, monkeypatch)
    assert bool(importer.asked) is asks


async def test_an_act_that_left_our_list_does_not_cause_checks(
    container: Container, monkeypatch: pytest.MonkeyPatch
) -> None:
    importer = PlayedImporter(Outcome.UNCHANGED)
    play(monkeypatch, importer, laws)
    await reported(container, 100 * HOUR, act_id="T0000000001")
    await run_for_a_moment(container, monkeypatch)
    assert importer.asked == []


async def test_a_failed_check_does_not_stop_the_worker(
    container: Container, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    importer = PlayedImporter(RuntimeError("a secret detail"))
    play(monkeypatch, importer, laws)
    await reported(container, 25 * HOUR)
    await run_for_a_moment(container, monkeypatch)
    assert len(importer.asked) > 1
    failures = [record for record in caplog.records if record.message == "law_refresh_failed"]
    assert failures
    assert "a secret detail" not in caplog.text


def play_command(monkeypatch: pytest.MonkeyPatch, container: Container, importer: PlayedImporter) -> None:
    @asynccontextmanager
    async def opened(_: object) -> AsyncIterator[Container]:
        yield container

    monkeypatch.setattr(cli, "open_container", opened)
    monkeypatch.setattr(cli, "load_settings", lambda: None)
    play(monkeypatch, importer, cli)


async def test_the_law_of_today_is_imported_before_old_editions(
    container: Container, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    importer, (first, second) = PlayedImporter(Outcome.IMPORTED), ACTS[:2]
    play_command(monkeypatch, container, importer)
    assert await cli.import_laws([first, second], history=True) == 0
    assert importer.asked == [first.act_id, second.act_id, f"old {first.act_id}", f"old {second.act_id}"]
    assert "You can use the platform now" in capsys.readouterr().out

    importer.asked.clear()
    assert await cli.import_laws([first], history=False) == 0
    assert importer.asked == [first.act_id]
    assert "You can use" not in capsys.readouterr().out


async def test_a_refused_edition_makes_the_command_fail(
    container: Container, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    play_command(monkeypatch, container, PlayedImporter(Outcome.REFUSED))
    assert await cli.import_laws([ACTS[0]], history=True) == 1
    output = capsys.readouterr().out
    assert f"{ACTS[0].act_id} rus 2026-01-01 refused" in output
    assert "problem: article 2 is missing" in output

    assert await cli.show_laws() == 0
    assert "import-laws" in capsys.readouterr().out  # nothing was stored, so the user is told how to start
    await reported(container, HOUR)
    await cli.show_laws()
    assert f"{ACTS[0].act_id} rus 2026-01-01 imported" in capsys.readouterr().out


async def test_an_act_outside_our_list_is_refused(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(sys, "argv", ["cli", "import-laws", "K0000000001"])
    assert cli.main() == 2
    assert "K0000000001" in capsys.readouterr().err
