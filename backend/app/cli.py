"""Commands for the person who runs the platform: ``python -m app.cli --help``."""

import argparse
import asyncio
import sys
from collections.abc import Sequence
from getpass import getpass

from app.adapters.embedder import ModelMissing, download_model
from app.core.container import open_container
from app.core.settings import load_settings
from app.database.accounts import AccountExists
from app.database.law import PostgresLibrary
from app.knowledge.acts import ACTS, Act
from app.knowledge.library import ImportResult, Outcome
from app.ports import SourceUnavailable, StoreUnavailable
from app.security.passwords import SHORTEST, WeakPassword, hash_password
from app.services.accounts import remove_user
from app.services.laws import AlreadyImporting, open_importer
from app.services.stores import open_accounts, open_documents

_USER_COMMANDS = {
    "add-user": "create an account; asks for its password",
    "set-password": "give an account a new password; signs it out everywhere",
    "disable-user": "keep the account and its data, but let nobody sign in",
    "enable-user": "let the user sign in again",
    "remove-user": "delete the account with its tasks, reports and contracts",
}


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

    def show(results: list[ImportResult]) -> None:
        nonlocal failed
        for result in results:
            print(_line(result), flush=True)
            failed += result.outcome in (Outcome.REFUSED, Outcome.UNAVAILABLE)

    async with open_container(load_settings()) as container, open_importer(container) as importer:
        for act in acts:
            show(await importer.update(act))
        if history:
            print(
                "You can use the platform now. The earlier editions follow, for questions about the past.",
                flush=True,
            )
            for act in acts:
                show(await importer.import_history(act))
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


async def check_contracts() -> int:
    async with open_container(load_settings()) as container:
        count, broken = await open_documents(container).check()
    print(f"{count - len(broken)} of {count} contracts can be opened.")
    for document_id in broken:
        print(f"    not readable: {document_id}")
    return 1 if broken else 0


async def change_user(command: str, email: str, password_hash: str) -> bool:
    """``False``: there is no such user."""
    async with open_container(load_settings()) as container:
        accounts = open_accounts(container)
        match command:
            case "add-user":
                await accounts.add(email, password_hash)
                return True
            case "set-password":
                return await accounts.set_password(email, password_hash)
            case "remove-user":
                return await remove_user(container, email)
            case _:
                return await accounts.set_disabled(email, command == "disable-user")


def _user_command(command: str, email: str) -> int:
    password_hash = ""
    if command in ("add-user", "set-password"):
        password = getpass(f"Password, at least {SHORTEST} characters: ")
        if getpass("The same again: ") != password:
            print("These were two different passwords. Nothing was changed.", file=sys.stderr)
            return 1
        password_hash = hash_password(password)
    elif command == "remove-user" and input("This cannot be undone. Type the address again: ") != email:
        print("Nothing was removed.", file=sys.stderr)
        return 1
    if not asyncio.run(change_user(command, email, password_hash)):
        print("There is no such user.", file=sys.stderr)
        return 1
    print("Done.")
    return 0


def _email(value: str) -> str:
    if "@" not in value or not 3 <= len(value) <= 254:
        raise argparse.ArgumentTypeError("not an e-mail address")
    return value


def _arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="python -m app.cli")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("download-model", help="fetch the embedding model (590 MB)")
    laws = commands.add_parser("import-laws", help="import the acts, or bring them up to date")
    laws.add_argument("acts", nargs="*", metavar="ACT_ID", help="only these acts, for example K1500000414")
    laws.add_argument("--no-history", action="store_true", help="only the current editions")
    commands.add_parser("laws", help="show what we have and what the last import said")
    commands.add_parser(
        "check-contracts", help="open every stored contract once, for example after a restore"
    )
    for name, purpose in _USER_COMMANDS.items():
        commands.add_parser(name, help=purpose).add_argument("email", type=_email, metavar="EMAIL")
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
            case "laws":
                return asyncio.run(show_laws())
            case "check-contracts":
                return asyncio.run(check_contracts())
            case command:
                return _user_command(command, arguments.email)
    except ModelMissing as error:
        print(f"{error}\nStart with: python -m app.cli download-model", file=sys.stderr)
    except WeakPassword as error:
        print(f"{error}. Nothing was changed.", file=sys.stderr)
    except AccountExists:
        print("This address has an account already.", file=sys.stderr)
    except EOFError:
        print("This command asks a question and got no answer. Nothing was changed.", file=sys.stderr)
    except AlreadyImporting:
        print(
            "Another import is running: this command in another window, or the worker, which looks for\n"
            "changes once a day. Start this one again later. It goes on with what is still missing.",
            file=sys.stderr,
        )
    except (SourceUnavailable, StoreUnavailable) as error:
        print(f"{type(error).__name__}: {error}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
