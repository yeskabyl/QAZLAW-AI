"""What an official source gives us, before parsing. Nothing here depends on one particular website."""

from datetime import date
from typing import Annotated

from pydantic import AwareDatetime, HttpUrl, StringConstraints

from app.schemas.base import ActId, Language, NonEmpty, Schema
from app.schemas.legal import ActStatus

# It becomes part of a URL, so it may not contain anything but these characters.
DocumentId = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$")]


class SourceEdition(Schema):
    """One record in the source's list of editions of an act."""

    document_id: DocumentId
    edition_date: date
    is_current: bool
    status: ActStatus


class SourceDocument(Schema):
    """One edition of an act in one language, as downloaded. The HTML is untrusted input."""

    document_id: DocumentId
    act_id: ActId
    language: Language
    edition_date: date
    status: ActStatus
    title: NonEmpty
    act_type: NonEmpty
    act_number: str | None
    adoption_date: date | None  # None if the official name does not state it
    html: NonEmpty
    source_url: HttpUrl
    retrieved_at: AwareDatetime
