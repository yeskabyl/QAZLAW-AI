"""Human approval. A decision covers exactly one action on exactly one payload, and it expires."""

from enum import StrEnum
from typing import Self

from pydantic import AwareDatetime, model_validator

from app.schemas.base import NonEmpty, Schema, Sha256


class ApprovalKind(StrEnum):
    SEND_DOCUMENT = "send_document"  # includes sending contract text to the model provider
    CHANGE_CONTRACT = "change_contract"
    EXTERNAL_ACTION = "external_action"
    CONFIRM_INTERPRETATION = "confirm_interpretation"


class ApprovalRequest(Schema):
    approval_id: NonEmpty
    kind: ApprovalKind
    summary: NonEmpty  # what the person is asked to allow, in their language
    recipient: str | None = None  # who receives the data, for anything that leaves the platform
    payload_sha256: Sha256  # the exact bytes that will be used if approved
    requested_at: AwareDatetime
    expires_at: AwareDatetime

    @model_validator(mode="after")
    def _names_the_recipient(self) -> Self:
        if self.kind in (ApprovalKind.SEND_DOCUMENT, ApprovalKind.EXTERNAL_ACTION) and not self.recipient:
            raise ValueError("an approval to send something must name who receives it")
        return self


class ApprovalDecision(Schema):
    approval_id: NonEmpty
    approved: bool
    decided_by: NonEmpty  # the user's ID; an agent cannot be named here because only the API writes it
    decided_at: AwareDatetime


def permits(
    request: ApprovalRequest, decision: ApprovalDecision | None, payload_sha256: str, now: AwareDatetime
) -> bool:
    """May the action go ahead with this payload, now? Changing the payload voids the approval."""
    return (
        decision is not None
        and decision.approval_id == request.approval_id
        and decision.approved
        and payload_sha256 == request.payload_sha256
        and now < request.expires_at
    )
