"""Create random secrets for a new installation. Existing files are never changed.

Docker Compose runs this once, before anything else, so a fresh clone needs no manual setup and no
default password exists. With ``--old-key`` it asks for the encryption key of an earlier installation: that is
the first step to bring a backup back on another computer.
"""

import base64
import binascii
import os
import secrets
import sys
from collections.abc import Callable, Mapping
from getpass import getpass
from pathlib import Path

_PASSWORD, _KEY = "qazlaw_database_password", "qazlaw_encryption_key"
_KEY_BYTES = 32

# The database container runs as another user and must read its own password. Nobody else needs the key.
_FILES: Mapping[str, tuple[Callable[[], str], int]] = {
    _PASSWORD: (lambda: secrets.token_urlsafe(32), 0o444),
    _KEY: (lambda: base64.urlsafe_b64encode(os.urandom(_KEY_BYTES)).decode(), 0o400),
}


def _create(directory: Path, name: str, value: str) -> bool:
    """``False`` if the file exists already."""
    try:
        descriptor = os.open(directory / name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, _FILES[name][1])
    except FileExistsError:
        return False
    with os.fdopen(descriptor, "w", encoding="ascii") as file:
        file.write(value)
    return True


def create_missing(directory: Path) -> list[str]:
    return [name for name, (generate, _) in _FILES.items() if _create(directory, name, generate())]


def take_over(directory: Path, key: str) -> None:
    """Use the key of an earlier installation. Raises ``ValueError`` with a reason that a person can read."""
    try:
        size = len(base64.urlsafe_b64decode(key.encode("ascii")))
    except (binascii.Error, ValueError):
        size = 0
    if size != _KEY_BYTES:
        raise ValueError("This is not an encryption key of this platform. Nothing was changed.")
    if not _create(directory, _KEY, key) and (directory / _KEY).read_text("ascii") != key:
        raise ValueError("This installation has another key already. Nothing was changed.")


if __name__ == "__main__":
    folder = Path(sys.argv[1])
    if sys.argv[2:] == ["--old-key"]:
        try:
            take_over(folder, getpass("Encryption key of the earlier installation: ").strip())
        except ValueError as error:
            raise SystemExit(str(error)) from None
        print("The key is in place.")
    for item in create_missing(folder):
        print(f"created {item}")
