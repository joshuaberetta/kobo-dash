"""espo_feeds, and tables.source: EspoCRM records kept as library tables (plans/espo-source-plan.md)

Revision ID: 0014
Revises: 0013
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "tables", sa.Column("source", sa.String(8), server_default="upload", nullable=False)
    )
    op.create_table(
        "espo_feeds",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column(
            "table_id",
            sa.BigInteger(),
            sa.ForeignKey("tables.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "connection_id",
            sa.BigInteger(),
            sa.ForeignKey("espo_connections.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("entity", sa.String(60), nullable=False),
        sa.Column("fields", JSONB(), nullable=False),
        sa.Column("where", JSONB(), server_default="[]", nullable=False),
        sa.Column("refresh_seconds", sa.Integer(), server_default="300", nullable=False),
        sa.Column("status", sa.String(16), server_default="waiting", nullable=False),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("last_success", sa.DateTime(timezone=True), nullable=True),
        sa.Column("failures", sa.Integer(), server_default="0", nullable=False),
        sa.Column("seen", sa.Text(), nullable=True),
        sa.Column(
            "next_poll_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )
    op.create_index("ix_espo_feeds_table_id", "espo_feeds", ["table_id"], unique=True)
    op.create_index("ix_espo_feeds_connection_id", "espo_feeds", ["connection_id"])
    op.create_index("ix_espo_feeds_next_poll_at", "espo_feeds", ["next_poll_at"])


def downgrade() -> None:
    op.drop_table("espo_feeds")
    op.drop_column("tables", "source")
