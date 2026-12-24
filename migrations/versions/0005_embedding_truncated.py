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
    # Truncation was never recorded before, so existing rows start as not truncated;
    # `immicite embed` sets the true value from their text. The default is dropped so every
    # insert must supply one.
    op.execute("ALTER TABLE segments ADD COLUMN embedding_truncated boolean NOT NULL DEFAULT false")
    op.execute("ALTER TABLE segments ALTER COLUMN embedding_truncated DROP DEFAULT")


def downgrade() -> None:
    op.execute("ALTER TABLE segments DROP COLUMN embedding_truncated")
