"""Every answer is recorded with what was retrieved and cited, its tokens, cost and latency.

Revision ID: 0006
Revises: 0005
"""

from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # `model` and the token counts are null when the model call failed.
    op.execute(
        """
        CREATE TABLE answers (
            id uuid PRIMARY KEY,
            asked_at timestamptz NOT NULL DEFAULT now(),
            question text NOT NULL,
            kind text NOT NULL,
            model text,
            retrieved jsonb NOT NULL,
            cited_refs text[] NOT NULL,
            uncited_parts int NOT NULL,
            input_tokens int,
            output_tokens int,
            cost_usd numeric(10, 6) NOT NULL,
            latency_ms int NOT NULL,
            error text,
            answer jsonb NOT NULL
        )
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE answers")
