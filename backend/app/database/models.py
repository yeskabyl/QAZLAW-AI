"""Tables. Migrations are written by hand; a test checks that they produce exactly these tables."""

from datetime import date, datetime
from typing import Any
from uuid import UUID

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    DateTime,
    ForeignKey,
    Index,
    LargeBinary,
    MetaData,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

_NAMES = {
    "ix": "ix_%(table_name)s_%(column_0_N_name)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_N_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=_NAMES)
    type_annotation_map = {  # noqa: RUF012  # read by SQLAlchemy
        datetime: DateTime(timezone=True),
        dict[str, Any]: JSONB,
        list[Any]: JSONB,
    }


class User(Base):
    __tablename__ = "users"

    id: Mapped[UUID] = mapped_column(primary_key=True, server_default=text("gen_random_uuid()"))
    email: Mapped[str] = mapped_column(String(254), unique=True)  # stored in lower case
    password_hash: Mapped[str] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    disabled: Mapped[bool] = mapped_column(server_default=text("false"))


class Session(Base):
    """A signed-in browser. Only the hash of the token is stored, so a copied table opens no account."""

    __tablename__ = "sessions"

    token_sha256: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    csrf_token: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    expires_at: Mapped[datetime] = mapped_column(index=True)


class Task(Base):
    """One user request, and its place in the queue.

    The queue is this table. A worker takes a row by writing a lease into it and keeps the lease alive
    while it works. If the worker dies, the lease runs out and another worker continues.
    """

    __tablename__ = "tasks"
    __table_args__ = (Index("ix_tasks_waiting", "created_at", postgresql_where=text("runnable")),)

    id: Mapped[UUID] = mapped_column(primary_key=True, server_default=text("gen_random_uuid()"))
    owner_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    request: Mapped[dict[str, Any]]
    status: Mapped[str] = mapped_column(String(20), server_default="queued")  # copied from the events
    version: Mapped[int] = mapped_column(server_default="0")  # number of the last event
    runnable: Mapped[bool] = mapped_column(server_default=text("true"))
    cancel_requested: Mapped[bool] = mapped_column(server_default=text("false"))
    attempts: Mapped[int] = mapped_column(server_default="0")  # times taken since the last orderly end
    worker_id: Mapped[str | None] = mapped_column(String(64))
    lease_until: Mapped[datetime | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class TaskEvent(Base):
    __tablename__ = "task_events"

    task_id: Mapped[UUID] = mapped_column(ForeignKey("tasks.id", ondelete="CASCADE"), primary_key=True)
    seq: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    actor: Mapped[str] = mapped_column(String(32))
    at: Mapped[datetime]
    event: Mapped[dict[str, Any]]


class AgentMessageRow(Base):
    __tablename__ = "agent_messages"

    id: Mapped[UUID] = mapped_column(primary_key=True)
    task_id: Mapped[UUID] = mapped_column(ForeignKey("tasks.id", ondelete="CASCADE"), index=True)
    sent_at: Mapped[datetime]
    message: Mapped[dict[str, Any]]


class TraceSpanRow(Base):
    __tablename__ = "trace_spans"

    id: Mapped[UUID] = mapped_column(primary_key=True)
    task_id: Mapped[UUID] = mapped_column(ForeignKey("tasks.id", ondelete="CASCADE"), index=True)
    parent_id: Mapped[UUID | None]
    agent: Mapped[str | None] = mapped_column(String(32))
    kind: Mapped[str] = mapped_column(String(20))
    name: Mapped[str] = mapped_column(String(120))
    started_at: Mapped[datetime]
    ended_at: Mapped[datetime | None]
    attempt: Mapped[int]
    failure: Mapped[str | None] = mapped_column(String(32))
    usage: Mapped[dict[str, Any]]
    input_ref: Mapped[str | None] = mapped_column(String(64))
    output_ref: Mapped[str | None] = mapped_column(String(64))


class Content(Base):
    """What agents and tools read and wrote, encrypted. Trace records only refer to it."""

    __tablename__ = "contents"

    task_id: Mapped[UUID] = mapped_column(ForeignKey("tasks.id", ondelete="CASCADE"), primary_key=True)
    ref: Mapped[str] = mapped_column(String(64), primary_key=True)  # SHA-256 of the content
    sealed: Mapped[bytes] = mapped_column(LargeBinary)


class Document(Base):
    """An uploaded contract. The file lies encrypted in the storage folder, under this ID."""

    __tablename__ = "documents"

    id: Mapped[UUID] = mapped_column(primary_key=True, server_default=text("gen_random_uuid()"))
    owner_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    name_sealed: Mapped[bytes] = mapped_column(LargeBinary)  # a file name often contains a person's name
    kind: Mapped[str] = mapped_column(String(4))
    size: Mapped[int]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    delete_after: Mapped[datetime] = mapped_column(index=True)
    parsed_sealed: Mapped[bytes | None] = mapped_column(LargeBinary)  # clauses and hidden personal data


class LawEdition(Base):
    """One published text of an act in one language, and what the source says about it.

    The source can correct a text without changing its date, and we can correct the rules that read it.
    Then the old row stays, no longer active.
    """

    __tablename__ = "law_editions"
    __table_args__ = (
        UniqueConstraint(
            "act_id",
            "language",
            "edition_date",
            "content_sha256",
            "reading",
            name="uq_law_editions_page_and_reading",  # by the rule it would be too long for PostgreSQL
        ),
        Index(
            "ix_law_editions_active", "language", "act_id", "edition_date", postgresql_where=text("active")
        ),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, server_default=text("gen_random_uuid()"))
    act_id: Mapped[str] = mapped_column(String(11))
    language: Mapped[str] = mapped_column(String(3))
    edition_date: Mapped[date]
    content_sha256: Mapped[str] = mapped_column(String(64))
    reading: Mapped[int] = mapped_column(server_default=text("1"))  # READING when it was read
    document_id: Mapped[UUID]
    title: Mapped[str] = mapped_column(Text)
    act_type: Mapped[str] = mapped_column(Text)
    act_number: Mapped[str | None] = mapped_column(Text)
    adoption_date: Mapped[date | None]
    applies_since: Mapped[date | None]
    source_url: Mapped[str] = mapped_column(Text)
    retrieved_at: Mapped[datetime]
    status: Mapped[str] = mapped_column(String(20))
    status_checked_at: Mapped[datetime]
    out_of_force_since: Mapped[date | None]
    next_edition_date: Mapped[date | None]
    notices: Mapped[list[Any]]  # about the act as a whole
    active: Mapped[bool] = mapped_column(server_default=text("true"))


class LawArticle(Base):
    """The words of one article. An article that did not change is one row for all editions."""

    __tablename__ = "law_articles"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)  # hash of everything below
    act_id: Mapped[str] = mapped_column(String(11))
    language: Mapped[str] = mapped_column(String(3))
    number: Mapped[str] = mapped_column(String(30))
    title: Mapped[str] = mapped_column(Text)
    text: Mapped[str] = mapped_column(Text)


class LawEditionArticle(Base):
    """An article in its place in one edition. Notices belong here: they come and go with editions."""

    __tablename__ = "law_edition_articles"

    edition_id: Mapped[UUID] = mapped_column(
        ForeignKey("law_editions.id", ondelete="CASCADE"), primary_key=True
    )
    number: Mapped[str] = mapped_column(String(30), primary_key=True)
    article_id: Mapped[str] = mapped_column(ForeignKey("law_articles.id"), index=True)
    position: Mapped[int]
    anchor: Mapped[str | None] = mapped_column(String(20))
    headings: Mapped[list[Any]]
    notices: Mapped[list[Any]]
    conflicting: Mapped[bool]


class LawPassage(Base):
    """A part of an article with its vector: what search looks through."""

    __tablename__ = "law_passages"

    article_id: Mapped[str] = mapped_column(
        ForeignKey("law_articles.id", ondelete="CASCADE"), primary_key=True
    )
    position: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    text: Mapped[str] = mapped_column(Text)
    model: Mapped[str] = mapped_column(String(60))  # vectors of two models are never compared
    vector: Mapped[Any] = mapped_column(Vector(1024))


class LawImport(Base):
    """The import report: what was asked, what came of it, and what a person should look at."""

    __tablename__ = "law_imports"

    id: Mapped[UUID] = mapped_column(primary_key=True, server_default=text("gen_random_uuid()"))
    at: Mapped[datetime] = mapped_column(server_default=func.now(), index=True)
    act_id: Mapped[str] = mapped_column(String(11))
    language: Mapped[str] = mapped_column(String(3))
    outcome: Mapped[str] = mapped_column(String(20))
    edition_date: Mapped[date | None]
    articles: Mapped[int]
    new_articles: Mapped[int]
    problems: Mapped[list[Any]]
    warnings: Mapped[list[Any]]
