"""Which rules read an edition. After a correction of the rules, the next import reads it again."""

import sqlalchemy as sa
from alembic import op

revision = "0005"
down_revision = "0004"

_OLD_KEY = "uq_law_editions_act_id_language_edition_date_content_sha256"
_NEW_KEY = "uq_law_editions_page_and_reading"
_KEY = ["act_id", "language", "edition_date", "content_sha256"]


def upgrade() -> None:
    op.add_column("law_editions", sa.Column("reading", sa.Integer, server_default="1", nullable=False))
    op.drop_constraint(_OLD_KEY, "law_editions")
    op.create_unique_constraint(_NEW_KEY, "law_editions", [*_KEY, "reading"])


def downgrade() -> None:
    # Of each page only one reading can stay: the last one that was in use.
    op.execute(
        "DELETE FROM law_editions AS old USING law_editions AS new"
        " WHERE (old.act_id, old.language, old.edition_date, old.content_sha256)"
        " = (new.act_id, new.language, new.edition_date, new.content_sha256) AND old.reading < new.reading"
    )
    op.drop_constraint(_NEW_KEY, "law_editions")
    op.create_unique_constraint(_OLD_KEY, "law_editions", _KEY)
    op.drop_column("law_editions", "reading")
