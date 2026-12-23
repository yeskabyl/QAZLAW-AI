"""Uploading, seeing and deleting contracts, and starting a review."""

from collections.abc import Sequence
from uuid import UUID

from fastapi import APIRouter, Request
from starlette.datastructures import UploadFile
from starlette.formparsers import MultiPartException, MultiPartParser

from app.api.access import AccountDep, ContainerDep, LimiterDep, within
from app.api.errors import ApiError, not_found
from app.api.tasks import AsOf, Started, start, today
from app.database.documents import StoredDocument
from app.orchestration.phrases import Phrase, say, why_rejected
from app.ports import ContractRejected
from app.schemas.base import Language, Schema
from app.schemas.state import TaskRequest
from app.security.limits import UPLOADS
from app.services.documents import accept
from app.services.stores import open_documents

documents = APIRouter(prefix="/documents", tags=["contracts"])


class _InMemory(MultiPartParser):
    """Never writes an upload to the disk, where it would lie unencrypted. ``BodyLimit`` keeps it small."""

    spool_max_size = 2**40


_FORM = {
    "requestBody": {
        "required": True,
        "content": {
            "multipart/form-data": {
                "schema": {
                    "type": "object",
                    "required": ["file"],
                    "properties": {
                        "file": {"type": "string", "format": "binary", "description": "PDF or DOCX"},
                        "language": {"type": "string", "enum": list(Language), "description": "of messages"},
                    },
                }
            }
        },
    }
}


@documents.post("/upload", status_code=201, openapi_extra=_FORM)
async def upload(
    request: Request, account: AccountDep, container: ContainerDep, limiter: LimiterDep
) -> StoredDocument:
    """A refusal is explained in the language of the form."""
    await within(limiter, UPLOADS, account.user_id)
    try:
        form = await _InMemory(request.headers, request.stream(), max_files=1, max_fields=1).parse()
    except (MultiPartException, KeyError) as error:
        raise ApiError(422, "invalid_request", "Send a form with one file") from error
    try:
        file, language = form.get("file"), str(form.get("language", Language.RU))
        if not isinstance(file, UploadFile) or language not in set(Language):
            raise ApiError(422, "invalid_request", "Check these fields: file, language")
        return await accept(container, account.user_id, file.filename or "", await file.read())
    except ContractRejected as error:
        why = why_rejected(error.reason, Language(language))
        raise ApiError(422, "file_refused", why, reason=error.reason) from error
    finally:
        await form.close()


@documents.get("")
async def all_documents(account: AccountDep, container: ContainerDep) -> Sequence[StoredDocument]:
    return await open_documents(container).owned_by(account.user_id)


@documents.get("/{document_id}")
async def one_document(document_id: UUID, account: AccountDep, container: ContainerDep) -> StoredDocument:
    found = await open_documents(container).find(account.user_id, str(document_id))
    if found is None:
        raise not_found()
    return found


@documents.delete("/{document_id}", status_code=204)
async def delete_document(document_id: UUID, account: AccountDep, container: ContainerDep) -> None:
    """The file, its text and the names in it. Reports about it stay, with placeholders."""
    if not await open_documents(container).delete(account.user_id, str(document_id)):
        raise not_found()


class Review(Schema):
    reply_language: Language
    as_of: AsOf = None  # the day on which the contract was signed; today without it


@documents.post("/{document_id}/analyze", status_code=202)
async def analyze(
    document_id: UUID, body: Review, account: AccountDep, container: ContainerDep, limiter: LimiterDep
) -> Started:
    document = await one_document(document_id, account, container)
    request = TaskRequest(
        text=say(Phrase.REVIEW, body.reply_language),
        reply_language=body.reply_language,
        as_of=body.as_of or today(),
        document_ids=(document.document_id,),
    )
    return await start(container, limiter, account, request)
