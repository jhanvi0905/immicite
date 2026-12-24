"""Segments record whether their embedding covers only the start of their text.

Revision ID: 0005
Revises: 0004
"""

from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Truncation was never recorded before, so existing embeddings start as not truncated;
    # the next embed of a segment sets the true value.
    op.execute("ALTER TABLE segments ADD COLUMN embedding_truncated boolean NOT NULL DEFAULT false")


def downgrade() -> None:
    op.execute("ALTER TABLE segments DROP COLUMN embedding_truncated")
