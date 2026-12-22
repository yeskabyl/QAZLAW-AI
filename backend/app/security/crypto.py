"""Encryption of stored documents and of everything agents read and wrote."""

import base64
import os

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from pydantic import SecretStr

_NONCE = 12


class Unreadable(Exception):
    """The data was changed, belongs to another record, or was encrypted with another key."""


class Cipher:
    """AES-256-GCM.

    ``context`` names the record that the data belongs to. It is not stored, but it is part of the check,
    so a value copied into another record does not decrypt.
    """

    def __init__(self, key: SecretStr) -> None:
        self._aead = AESGCM(base64.urlsafe_b64decode(key.get_secret_value()))

    def seal(self, plain: bytes, context: str) -> bytes:
        nonce = os.urandom(_NONCE)
        return nonce + self._aead.encrypt(nonce, plain, context.encode())

    def open(self, sealed: bytes, context: str) -> bytes:
        try:
            return self._aead.decrypt(sealed[:_NONCE], sealed[_NONCE:], context.encode())
        except (InvalidTag, ValueError) as error:
            raise Unreadable from error
