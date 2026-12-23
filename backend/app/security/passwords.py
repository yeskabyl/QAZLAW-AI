"""Passwords, hashed with Argon2id and the parameters that its library recommends."""

import secrets
from functools import cache

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

SHORTEST = 12
LONGEST = 200  # hashing a very long one would cost us, not the person who sends it

_hasher = PasswordHasher()


class WeakPassword(Exception):
    """Shorter or longer than we accept."""


def hash_password(password: str) -> str:
    if not SHORTEST <= len(password) <= LONGEST:
        raise WeakPassword(f"A password needs {SHORTEST} to {LONGEST} characters")
    return _hasher.hash(password)


@cache
def _of_nobody() -> str:
    return _hasher.hash(secrets.token_urlsafe(32))


def is_correct(password: str, stored: str | None) -> bool:
    """``stored`` is ``None`` for an unknown user. That takes just as long, so nobody can find out by the
    clock who has an account."""
    try:
        return _hasher.verify(stored or _of_nobody(), password) and stored is not None
    except (VerificationError, InvalidHashError):
        return False
