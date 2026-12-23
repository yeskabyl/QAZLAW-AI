"""Create random secrets for a new installation. Existing files are never changed.

Docker Compose runs this once, before anything else, so a fresh clone needs no manual setup and no
default password exists.
"""

import base64
import os
import secrets
import sys
from collections.abc import Callable, Mapping
from pathlib import Path

# The database container runs as another user and must read its own password. Nobody else needs the key.
_FILES: Mapping[str, tuple[Callable[[], str], int]] = {
    "qazlaw_database_password": (lambda: secrets.token_urlsafe(32), 0o444),
    "qazlaw_encryption_key": (lambda: base64.urlsafe_b64encode(os.urandom(32)).decode(), 0o400),
}


def create_missing(directory: Path) -> list[str]:
    created = []
    for name, (generate, mode) in _FILES.items():
        try:
            descriptor = os.open(directory / name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode)
        except FileExistsError:
            continue
        with os.fdopen(descriptor, "w", encoding="ascii") as file:
            file.write(generate())
        created.append(name)
    return created


if __name__ == "__main__":
    for item in create_missing(Path(sys.argv[1])):
        print(f"created {item}")
