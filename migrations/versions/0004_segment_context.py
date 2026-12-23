"""Segments gain a context built from their structure; full text covers context and body.

Revision ID: 0004
Revises: 0003
"""

from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None

# A generated column's expression cannot be altered, so tsv is dropped and added again.
_LANGUAGE = """
    CASE language
        WHEN 'fr' THEN 'french'::regconfig
        ELSE 'english'::regconfig
    END
"""


def _replace_tsv(text_expression: str) -> None:
    op.execute("DROP INDEX segments_current_tsv")
    op.execute("ALTER TABLE segments DROP COLUMN tsv")
    op.execute(
        f"""
        ALTER TABLE segments ADD COLUMN tsv tsvector
            GENERATED ALWAYS AS (to_tsvector({_LANGUAGE}, {text_expression})) STORED
        """
    )
    op.execute("CREATE INDEX segments_current_tsv ON segments USING gin (tsv) WHERE is_current")


def upgrade() -> None:
    # Where the segment sits: source title, heading path, ref and its parents' lead-ins
    # (ADR 0001). Rows written before this migration get an empty context until re-ingested.
    op.execute("ALTER TABLE segments ADD COLUMN context text NOT NULL DEFAULT ''")
    _replace_tsv("context || ' ' || body")


def downgrade() -> None:
    _replace_tsv("body")
    op.execute("ALTER TABLE segments DROP COLUMN context")
