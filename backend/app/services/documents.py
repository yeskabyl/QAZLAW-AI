"""Uploaded contracts: accepting them, and deleting what has reached its end."""

import asyncio
import logging
from datetime import UTC, datetime

from app.core.container import Container
from app.database.documents import StoredDocument
from app.documents.files import kind_of
from app.ports import ContractRejected
from app.schemas.contract import Rejection
from app.services.stores import open_accounts, open_documents

log = logging.getLogger(__name__)

MOST_STORED = 100  # contracts of one user, so that nobody can fill the disk

_LOOK_AGAIN_S = 3600
_LONGEST_NAME = 200


async def accept(container: Container, owner_id: str, name: str, data: bytes) -> StoredDocument:
    """Store an upload. Only its type and size are looked at here; the worker reads it, with limits.

    Raises ``ContractRejected``.
    """
    settings, documents = container.settings, open_documents(container)
    if len(data) > settings.max_upload_mb * 1024 * 1024:
        raise ContractRejected(Rejection.TOO_LARGE)
    kind = await asyncio.to_thread(kind_of, data)  # an archive with 200,000 entries takes two seconds
    if await documents.count(owner_id) >= MOST_STORED:
        raise ContractRejected(Rejection.TOO_MANY)
    shown = "".join(letter for letter in name if letter.isprintable()).strip()[-_LONGEST_NAME:]
    return await documents.add(owner_id, shown, kind, data, settings.document_days)


async def tidy_up(container: Container) -> None:
    """Runs in the worker for as long as it lives."""
    documents, accounts = open_documents(container), open_accounts(container)
    while True:
        try:
            await accounts.sweep(datetime.now(UTC))
            if count := await documents.sweep(datetime.now(UTC)):
                log.info("documents_deleted", extra={"count": count})
        except Exception as error:  # the edge of a job: the worker goes on, and the next round tries again
            log.error("documents_not_deleted", extra={"failure": type(error).__name__})
        await asyncio.sleep(_LOOK_AGAIN_S)
