"""The commands for users, as somebody would type them."""

import asyncio
from collections.abc import Awaitable, Callable, Sequence
from pathlib import Path

import pytest
from sqlalchemy import text

from app import cli
from app.core.container import Container
from app.security.passwords import is_correct
from app.services.documents import accept
from app.services.stores import open_accounts, open_documents
from tests.integration.conftest import service_settings
from tests.integration.test_documents import CONTRACT

pytestmark = pytest.mark.asyncio(loop_scope="session")

ADDRESS = "somebody@test.invalid"
PASSWORD = "an invented password"

Command = Callable[..., Awaitable[tuple[int, str]]]


@pytest.fixture
def command(
    container: Container, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> Command:
    settings = service_settings(storage_dir=tmp_path)
    monkeypatch.setattr(cli, "load_settings", lambda: settings)

    async def run(*words: str, typed: Sequence[str] = ()) -> tuple[int, str]:
        answers = iter(typed)
        monkeypatch.setattr("sys.argv", ["app.cli", *words])
        monkeypatch.setattr(cli, "getpass", lambda _: next(answers))
        monkeypatch.setattr("builtins.input", lambda _: next(answers))
        code = await asyncio.to_thread(cli.main)
        return code, "".join(capsys.readouterr())

    return run


async def test_a_new_user_can_sign_in_with_the_password_that_was_typed(
    container: Container, command: Command
) -> None:
    code, printed = await command("add-user", ADDRESS.upper(), typed=[PASSWORD, PASSWORD])
    assert (code, PASSWORD in printed) == (0, False)
    known = await open_accounts(container).credentials(ADDRESS)
    assert known
    assert is_correct(PASSWORD, known[1])
    code, printed = await command("add-user", ADDRESS, typed=[PASSWORD, PASSWORD])
    assert (code, "already" in printed) == (1, True)


@pytest.mark.parametrize("typed", [[PASSWORD, "another password"], ["short", "short"]])
async def test_a_password_that_is_mistyped_or_weak_changes_nothing(
    container: Container, command: Command, typed: list[str]
) -> None:
    code, printed = await command("add-user", ADDRESS, typed=typed)
    assert (code, "Nothing was changed" in printed) == (1, True)
    assert await open_accounts(container).id_of(ADDRESS) is None


async def test_a_disabled_user_can_come_back(container: Container, command: Command) -> None:
    accounts = open_accounts(container)
    await command("add-user", ADDRESS, typed=[PASSWORD, PASSWORD])
    assert (await command("disable-user", ADDRESS))[0] == 0
    assert await accounts.credentials(ADDRESS) is None
    assert (await command("enable-user", ADDRESS))[0] == 0
    assert await accounts.credentials(ADDRESS)


async def test_removing_a_user_leaves_no_file_and_no_row(
    container: Container, command: Command, tmp_path: Path
) -> None:
    await command("add-user", ADDRESS, typed=[PASSWORD, PASSWORD])
    user_id = await open_accounts(container).id_of(ADDRESS)
    assert user_id
    settings = container.settings.model_copy(update={"storage_dir": tmp_path})
    here = Container(settings, container.engine, container.sessions, container.redis)
    await accept(here, user_id, "contract.docx", CONTRACT)
    assert len(list(tmp_path.iterdir())) == 1

    assert (await command("remove-user", ADDRESS, typed=["another@test.invalid"]))[0] == 1
    assert len(await open_documents(here).owned_by(user_id)) == 1
    assert (await command("remove-user", ADDRESS, typed=[ADDRESS]))[0] == 0
    assert list(tmp_path.iterdir()) == []
    async with container.sessions() as session:
        assert await session.scalar(text("SELECT count(*) FROM documents")) == 0


async def test_a_command_that_nobody_can_answer_changes_nothing(
    container: Container, command: Command, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Started by another program, there is no keyboard: a clear sentence, and not a traceback."""

    def nobody(_: str) -> str:
        raise EOFError

    await command("add-user", ADDRESS, typed=[PASSWORD, PASSWORD])
    for name in ("remove-user", "set-password"):
        with monkeypatch.context() as patch:
            patch.setattr("sys.argv", ["app.cli", name, ADDRESS])
            patch.setattr("builtins.input", nobody)
            patch.setattr(cli, "getpass", nobody)
            assert await asyncio.to_thread(cli.main) == 1
    known = await open_accounts(container).credentials(ADDRESS)
    assert known
    assert is_correct(PASSWORD, known[1])


async def test_an_unknown_user_is_reported(command: Command) -> None:
    for words, typed in (("disable-user", []), ("set-password", [PASSWORD] * 2), ("remove-user", [ADDRESS])):
        code, printed = await command(words, ADDRESS, typed=typed)
        assert (code, "no such user" in printed) == (1, True)


async def test_contracts_that_cannot_be_opened_are_named(
    container: Container, command: Command, tmp_path: Path
) -> None:
    """After a restore with another key, or without the files, this must not look like success."""
    assert await command("check-contracts") == (0, "0 of 0 contracts can be opened.\n")
    await command("add-user", ADDRESS, typed=[PASSWORD, PASSWORD])
    user_id = await open_accounts(container).id_of(ADDRESS)
    assert user_id
    settings = container.settings.model_copy(update={"storage_dir": tmp_path})
    here = Container(settings, container.engine, container.sessions, container.redis)
    good, lost, file, clauses = [await accept(here, user_id, "a.docx", CONTRACT) for _ in range(4)]
    for document in (good, clauses):
        assert await open_documents(here).keep_parsed(document.document_id, b"invented clauses")
    assert await command("check-contracts") == (0, "4 of 4 contracts can be opened.\n")
    (tmp_path / f"{lost.document_id}.sealed").unlink()
    (tmp_path / f"{file.document_id}.sealed").write_bytes(b"sealed with another key")
    async with container.sessions.begin() as session:
        spoil = text("UPDATE documents SET parsed_sealed = 'sealed with another key' WHERE id = :id")
        await session.execute(spoil, {"id": clauses.document_id})
    code, printed = await command("check-contracts")
    assert (code, printed.splitlines()[0]) == (1, "1 of 4 contracts can be opened.")
    assert good.document_id not in printed
    for document in (lost, file, clauses):
        assert document.document_id in printed
