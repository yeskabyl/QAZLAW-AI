"""Uploaded contracts: encrypted files in a folder, and a row for each.

Everything a user asks for is filtered by owner in the query. The file is written before the row and removed
after it, so a row never points to nothing; what a crash leaves behind is swept away later.
"""

import asyncio
from collections.abc import Iterable, Iterator, Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID, uuid4

from pydantic import AwareDatetime, NonNegativeInt
from sqlalchemy import delete, func, select, update

from app.database.engine import Sessions
from app.database.models import Document
from app.database.tasks import transaction
from app.documents.files import FileKind
from app.schemas.base import NonEmpty, Schema
from app.security.crypto import Cipher, Unreadable

_SUFFIX, _HALF = ".sealed", ".half"
_FORGOTTEN_AFTER = timedelta(hours=1)  # a file without a row may belong to an upload that still runs


class StoredDocument(Schema):
    document_id: NonEmpty
    name: str
    kind: FileKind
    size: NonNegativeInt
    created_at: AwareDatetime
    delete_after: AwareDatetime


class PostgresDocuments:
    def __init__(self, sessions: Sessions, cipher: Cipher, folder: Path) -> None:
        self._sessions = sessions
        self._cipher = cipher
        self._folder = folder

    # --- For the owner ---

    async def add(self, owner_id: str, name: str, kind: FileKind, data: bytes, days: int) -> StoredDocument:
        document_id = uuid4()
        path = self._path(document_id)
        await asyncio.to_thread(_write, path, self._cipher.seal(data, f"{document_id}/file"))
        row = Document(
            id=document_id,
            owner_id=UUID(owner_id),
            name_sealed=self._cipher.seal(name.encode(), f"{document_id}/name"),
            kind=kind,
            size=len(data),
            delete_after=datetime.now(UTC) + timedelta(days=days),
        )
        try:
            async with transaction(self._sessions) as session:
                session.add(row)
                await session.flush()
                await session.refresh(row)
                return self._stored(row)
        except BaseException:
            path.unlink(missing_ok=True)
            raise

    async def find(self, owner_id: str, document_id: str) -> StoredDocument | None:
        async with transaction(self._sessions) as session:
            row = await session.scalar(
                select(Document).where(Document.id == UUID(document_id), Document.owner_id == UUID(owner_id))
            )
            return self._stored(row) if row else None

    async def owned_by(self, owner_id: str) -> Sequence[StoredDocument]:
        async with transaction(self._sessions) as session:
            rows = await session.scalars(
                select(Document)
                .where(Document.owner_id == UUID(owner_id))
                .order_by(Document.created_at.desc(), Document.id)
            )
            return [self._stored(row) for row in rows]

    async def count(self, owner_id: str) -> int:
        async with transaction(self._sessions) as session:
            mine = select(func.count()).select_from(Document).where(Document.owner_id == UUID(owner_id))
            return await session.scalar(mine) or 0

    async def delete(self, owner_id: str, document_id: str) -> bool:
        async with transaction(self._sessions) as session:
            removed = await session.scalar(
                delete(Document)
                .where(Document.id == UUID(document_id), Document.owner_id == UUID(owner_id))
                .returning(Document.id)
            )
        if removed is not None:
            self._path(removed).unlink(missing_ok=True)
        return removed is not None

    # --- For the worker ---

    async def file(self, document_id: str) -> tuple[FileKind, bytes] | None:
        async with transaction(self._sessions) as session:
            row = await session.get(Document, UUID(document_id))
            if row is None:
                return None
            kind: FileKind = "pdf" if row.kind == "pdf" else "docx"
        try:
            sealed = await asyncio.to_thread(self._path(UUID(document_id)).read_bytes)
        except FileNotFoundError:
            return None
        return kind, self._cipher.open(sealed, f"{document_id}/file")

    async def parsed(self, document_id: str) -> bytes | None:
        async with transaction(self._sessions) as session:
            sealed = await session.scalar(
                select(Document.parsed_sealed).where(Document.id == UUID(document_id))
            )
        return None if sealed is None else self._cipher.open(sealed, f"{document_id}/parsed")

    async def keep_parsed(self, document_id: str, result: bytes) -> bool:
        """``False`` if the document was deleted in the meantime."""
        async with transaction(self._sessions) as session:
            stored = await session.scalar(
                update(Document)
                .where(Document.id == UUID(document_id))
                .values(parsed_sealed=self._cipher.seal(result, f"{document_id}/parsed"))
                .returning(Document.id)
            )
        return stored is not None

    async def sweep(self, now: datetime) -> int:
        """Delete what has reached its last day, and files without a row. Returns the number of documents."""
        async with transaction(self._sessions) as session:
            expired = list(
                await session.scalars(
                    delete(Document).where(Document.delete_after <= now).returning(Document.id)
                )
            )
        async with transaction(self._sessions) as session:
            known = {self._path(key) for key in await session.scalars(select(Document.id))}
        await asyncio.to_thread(self._remove, [self._path(key) for key in expired])
        await asyncio.to_thread(self._remove, self._forgotten(known, now - _FORGOTTEN_AFTER))
        return len(expired)

    async def check(self) -> tuple[int, Sequence[str]]:
        """Open every contract once. Returns how many there are and the IDs of those that cannot be opened."""
        async with transaction(self._sessions) as session:
            every = [str(key) for key in await session.scalars(select(Document.id).order_by(Document.id))]
        broken = []
        for document_id in every:
            try:
                readable = await self.file(document_id) is not None
                await self.parsed(document_id)
            except Unreadable:
                readable = False
            if not readable:
                broken.append(document_id)
        return len(every), broken

    def _forgotten(self, known: set[Path], older_than: datetime) -> Iterator[Path]:
        for path in self._folder.glob("*"):
            ours = path.suffix in (_SUFFIX, _HALF)
            if ours and path not in known and path.stat().st_mtime < older_than.timestamp():
                yield path

    @staticmethod
    def _remove(paths: Iterable[Path]) -> None:
        for path in paths:
            path.unlink(missing_ok=True)

    def _path(self, document_id: UUID) -> Path:
        return self._folder / f"{document_id}{_SUFFIX}"

    def _stored(self, row: Document) -> StoredDocument:
        return StoredDocument(
            document_id=str(row.id),
            name=self._cipher.open(row.name_sealed, f"{row.id}/name").decode(),
            kind="pdf" if row.kind == "pdf" else "docx",
            size=row.size,
            created_at=row.created_at,
            delete_after=row.delete_after,
        )


def _write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    half = path.with_suffix(_HALF)
    half.write_bytes(data)
    half.replace(path)  # nobody ever sees half a file
