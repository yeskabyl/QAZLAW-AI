"""Our copy of the legislation: editions, articles, passages with vectors, and the import report."""

import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import Vector
from sqlalchemy.dialects.postgresql import JSONB

revision = "0003"
down_revision = "0002"

_TIME = sa.DateTime(timezone=True)


def _new_id() -> sa.Column[object]:
    return sa.Column("id", sa.Uuid, server_default=sa.text("gen_random_uuid()"), nullable=False)


def upgrade() -> None:
    op.create_table(
        "law_editions",
        _new_id(),
        sa.Column("act_id", sa.String(11), nullable=False),
        sa.Column("language", sa.String(3), nullable=False),
        sa.Column("edition_date", sa.Date, nullable=False),
        sa.Column("content_sha256", sa.String(64), nullable=False),
        sa.Column("document_id", sa.Uuid, nullable=False),
        sa.Column("title", sa.Text, nullable=False),
        sa.Column("act_type", sa.Text, nullable=False),
        sa.Column("act_number", sa.Text),
        sa.Column("adoption_date", sa.Date),
        sa.Column("applies_since", sa.Date),
        sa.Column("source_url", sa.Text, nullable=False),
        sa.Column("retrieved_at", _TIME, nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("status_checked_at", _TIME, nullable=False),
        sa.Column("out_of_force_since", sa.Date),
        sa.Column("next_edition_date", sa.Date),
        sa.Column("notices", JSONB, nullable=False),
        sa.Column("active", sa.Boolean, server_default=sa.text("true"), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_law_editions"),
        sa.UniqueConstraint(
            "act_id",
            "language",
            "edition_date",
            "content_sha256",
            name="uq_law_editions_act_id_language_edition_date_content_sha256",
        ),
    )
    op.create_index(
        "ix_law_editions_active",
        "law_editions",
        ["language", "act_id", "edition_date"],
        postgresql_where=sa.text("active"),
    )
    op.create_table(
        "law_articles",
        sa.Column("id", sa.String(64), nullable=False),
        sa.Column("act_id", sa.String(11), nullable=False),
        sa.Column("language", sa.String(3), nullable=False),
        sa.Column("number", sa.String(30), nullable=False),
        sa.Column("title", sa.Text, nullable=False),
        sa.Column("text", sa.Text, nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_law_articles"),
    )
    op.create_table(
        "law_edition_articles",
        sa.Column("edition_id", sa.Uuid, nullable=False),
        sa.Column("number", sa.String(30), nullable=False),
        sa.Column("article_id", sa.String(64), nullable=False),
        sa.Column("position", sa.Integer, nullable=False),
        sa.Column("anchor", sa.String(20)),
        sa.Column("headings", JSONB, nullable=False),
        sa.Column("notices", JSONB, nullable=False),
        sa.Column("conflicting", sa.Boolean, nullable=False),
        sa.PrimaryKeyConstraint("edition_id", "number", name="pk_law_edition_articles"),
        sa.ForeignKeyConstraint(
            ["edition_id"], ["law_editions.id"], name="fk_law_edition_articles_edition_id", ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["article_id"], ["law_articles.id"], name="fk_law_edition_articles_article_id"
        ),
    )
    op.create_index("ix_law_edition_articles_article_id", "law_edition_articles", ["article_id"])
    op.create_table(
        "law_passages",
        sa.Column("article_id", sa.String(64), nullable=False),
        sa.Column("position", sa.Integer, nullable=False, autoincrement=False),
        sa.Column("text", sa.Text, nullable=False),
        sa.Column("model", sa.String(60), nullable=False),
        sa.Column("vector", Vector(1024), nullable=False),
        sa.PrimaryKeyConstraint("article_id", "position", name="pk_law_passages"),
        sa.ForeignKeyConstraint(
            ["article_id"], ["law_articles.id"], name="fk_law_passages_article_id", ondelete="CASCADE"
        ),
    )
    op.create_table(
        "law_imports",
        _new_id(),
        sa.Column("at", _TIME, server_default=sa.func.now(), nullable=False),
        sa.Column("act_id", sa.String(11), nullable=False),
        sa.Column("language", sa.String(3), nullable=False),
        sa.Column("outcome", sa.String(20), nullable=False),
        sa.Column("edition_date", sa.Date),
        sa.Column("articles", sa.Integer, nullable=False),
        sa.Column("new_articles", sa.Integer, nullable=False),
        sa.Column("problems", JSONB, nullable=False),
        sa.Column("warnings", JSONB, nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_law_imports"),
    )
    op.create_index("ix_law_imports_at", "law_imports", ["at"])


def downgrade() -> None:
    for table in ("law_imports", "law_passages", "law_edition_articles", "law_articles", "law_editions"):
        op.drop_table(table)
