"""Asking a person before anything leaves the platform."""

import hashlib
from datetime import timedelta
from uuid import uuid4

from app.harness.session import TaskSession
from app.harness.trace import Interrupted
from app.schemas.approval import ApprovalKind, ApprovalRequest, permits

VALID_FOR = timedelta(hours=24)


class ApprovalNeeded(Interrupted):
    """Stops the work until a person decides. The task is parked and no worker waits for it."""

    def __init__(self, request: ApprovalRequest) -> None:
        super().__init__(request.kind.value)
        self.request = request


def payload_hash(payload: str) -> str:
    return hashlib.sha256(payload.encode()).hexdigest()


def is_approved(
    session: TaskSession, kind: ApprovalKind, payload: str, summary: str, recipient: str | None
) -> bool:
    """Whether a person allowed exactly this payload.

    ``False`` means that they refused. If nobody has decided, or the approval has run out, this raises
    ``ApprovalNeeded``.
    """
    digest, now, state = payload_hash(payload), session.now(), session.state
    asked = [item for item in state.approvals.values() if (item.kind, item.payload_sha256) == (kind, digest)]
    for request in asked:
        decision = state.decisions.get(request.approval_id)
        if permits(request, decision, digest, now):
            return True
        if decision is not None and not decision.approved:
            return False
    for request in asked:
        if request.approval_id not in state.decisions and now < request.expires_at:
            raise ApprovalNeeded(request)
    raise ApprovalNeeded(
        ApprovalRequest(
            approval_id=str(uuid4()),
            kind=kind,
            summary=summary,
            recipient=recipient,
            payload_sha256=digest,
            requested_at=now,
            expires_at=now + VALID_FOR,
        )
    )
