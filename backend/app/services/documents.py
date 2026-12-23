"""Uploaded contracts: accepting them, and deleting them when their time is up."""

import asyncio
import logging
from datetime import UTC, datetime

from app.core.container import Container
from app.database.documents import PostgresDocuments, StoredDocument
from app.documents.files import kind_of
from app.ports import ContractRejected
from app.schemas.contract import Rejection
from app.security.crypto import Cipher

log = logging.getLogger(__name__)

_LOOK_AGAIN_S = 3600
_LONGEST_NAME = 200


def open_documents(container: Container) -> PostgresDocuments:
    settings = container.settings
    return PostgresDocuments(container.sessions, Cipher(settings.encryption_key), settings.storage_dir)


async def accept(container: Container, owner_id: str, name: str, data: bytes) -> StoredDocument:
    """Store an upload. Only its type and size are looked at here; the worker reads it, with limits.

    Raises ``ContractRejected``.
    """
    settings = container.settings
    if len(data) > settings.max_upload_mb * 1024 * 1024:
        raise ContractRejected(Rejection.TOO_LARGE)
    kind = kind_of(data)
    shown = "".join(letter for letter in name if letter.isprintable()).strip()[-_LONGEST_NAME:]
    return await open_documents(container).add(owner_id, shown, kind, data, settings.document_days)


async def tidy_up(container: Container) -> None:
    """Runs in the worker for as long as it lives."""
    documents = open_documents(container)
    while True:
        try:
            if count := await documents.sweep(datetime.now(UTC)):
                log.info("documents_deleted", extra={"count": count})
        except Exception as error:  # the edge of a job: the worker goes on, and the next round tries again
            log.error("documents_not_deleted", extra={"failure": type(error).__name__})
        await asyncio.sleep(_LOOK_AGAIN_S)
