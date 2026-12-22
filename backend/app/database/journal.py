"""The trace in PostgreSQL. Spans and messages are plain rows; content is encrypted."""

import hashlib
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert

from app.database.engine import Sessions
from app.database.models import AgentMessageRow, Content, TraceSpanRow
from app.database.tasks import transaction
from app.harness.contracts import AgentMessage, TraceSpan
from app.security.crypto import Cipher


class PostgresJournal:
    """Implements ``Journal``."""

    def __init__(self, sessions: Sessions, cipher: Cipher) -> None:
        self._sessions = sessions
        self._cipher = cipher

    async def record_span(self, span: TraceSpan) -> None:
        async with transaction(self._sessions) as session:
            session.add(
                TraceSpanRow(
                    id=UUID(span.span_id),
                    task_id=UUID(span.task_id),
                    parent_id=UUID(span.parent_id) if span.parent_id else None,
                    agent=span.agent,
                    kind=span.kind,
                    name=span.name,
                    started_at=span.started_at,
                    ended_at=span.ended_at,
                    attempt=span.attempt,
                    failure=span.failure,
                    usage=span.usage.model_dump(mode="json"),
                    input_ref=span.input_ref,
                    output_ref=span.output_ref,
                )
            )

    async def spans(self, task_id: str) -> list[TraceSpan]:
        async with transaction(self._sessions) as session:
            rows = await session.scalars(
                select(TraceSpanRow)
                .where(TraceSpanRow.task_id == UUID(task_id))
                .order_by(TraceSpanRow.started_at, TraceSpanRow.id)
            )
            return [
                TraceSpan.model_validate(
                    {
                        "span_id": str(row.id),
                        "parent_id": str(row.parent_id) if row.parent_id else None,
                        "task_id": task_id,
                        **{
                            name: getattr(row, name)
                            for name in TraceSpan.model_fields.keys() - {"span_id", "parent_id", "task_id"}
                        },
                    }
                )
                for row in rows
            ]

    async def record_message(self, message: AgentMessage) -> None:
        async with transaction(self._sessions) as session:
            session.add(
                AgentMessageRow(
                    id=UUID(message.message_id),
                    task_id=UUID(message.task_id),
                    sent_at=message.sent_at,
                    message=message.model_dump(mode="json"),
                )
            )

    async def messages(self, task_id: str) -> list[AgentMessage]:
        async with transaction(self._sessions) as session:
            rows = await session.scalars(
                select(AgentMessageRow.message)
                .where(AgentMessageRow.task_id == UUID(task_id))
                .order_by(AgentMessageRow.sent_at, AgentMessageRow.id)
            )
            return [AgentMessage.model_validate(row) for row in rows]

    async def keep(self, task_id: str, content: str) -> str:
        plain = content.encode()
        ref = hashlib.sha256(plain).hexdigest()
        sealed = self._cipher.seal(plain, f"{task_id}/{ref}")
        async with transaction(self._sessions) as session:
            await session.execute(
                insert(Content).values(task_id=UUID(task_id), ref=ref, sealed=sealed).on_conflict_do_nothing()
            )
        return ref

    async def read(self, task_id: str, ref: str) -> str | None:
        async with transaction(self._sessions) as session:
            sealed = await session.scalar(
                select(Content.sealed).where(Content.task_id == UUID(task_id), Content.ref == ref)
            )
        return None if sealed is None else self._cipher.open(sealed, f"{task_id}/{ref}").decode()
