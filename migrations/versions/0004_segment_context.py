"""Segments gain a context built from their structure; full text covers context and body.

Revision ID: 0004
Revises: 0003
"""

from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None

_TEXT_SEARCH_CONFIG = """
    CASE language
        WHEN 'fr' THEN 'french'::regconfig
        ELSE 'english'::regconfig
    END
"""


def _replace_tsv(text_expression: str) -> None:
    # A generated column's expression cannot be altered, so tsv is dropped and added again.
    op.execute("DROP INDEX segments_current_tsv")
    op.execute("ALTER TABLE segments DROP COLUMN tsv")
    op.execute(
        f"""
        ALTER TABLE segments ADD COLUMN tsv tsvector
            GENERATED ALWAYS AS (to_tsvector({_TEXT_SEARCH_CONFIG}, {text_expression})) STORED
        """
    )
    op.execute("CREATE INDEX segments_current_tsv ON segments USING gin (tsv) WHERE is_current")


def upgrade() -> None:
    # Where the segment sits: source title, heading path, ref and its parents' lead-ins
    # (ADR 0001). It is built from the parsed document, so SQL cannot backfill it: existing
    # rows get '' until re-ingested. The default is dropped so every insert must supply one.
    op.execute("ALTER TABLE segments ADD COLUMN context text NOT NULL DEFAULT ''")
    op.execute("ALTER TABLE segments ALTER COLUMN context DROP DEFAULT")
    _replace_tsv("context || ' ' || body")


def downgrade() -> None:
    _replace_tsv("body")
    op.execute("ALTER TABLE segments DROP COLUMN context")
