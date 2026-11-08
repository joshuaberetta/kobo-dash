"""espo_connections: owners' EspoCRM API users, their keys encrypted (plans/espo-source-plan.md)

Revision ID: 0013
Revises: 0012
"""

import sqlalchemy as sa
from alembic import op

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "espo_connections",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("owner_id", sa.BigInteger(), sa.ForeignKey("owners.id"), nullable=False),
        sa.Column("name", sa.String(60), nullable=False),
        sa.Column("base_url", sa.Text(), nullable=False),
        sa.Column("api_user", sa.Text(), nullable=False),
        sa.Column("key_id", sa.String(16), nullable=False),
        sa.Column("key_ciphertext", sa.Text(), nullable=False),
        sa.Column("status", sa.String(16), server_default="ok", nullable=False),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("checked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.UniqueConstraint("owner_id", "name"),
    )
    op.create_index("ix_espo_connections_owner_id", "espo_connections", ["owner_id"])


def downgrade() -> None:
    op.drop_index("ix_espo_connections_owner_id", "espo_connections")
    op.drop_table("espo_connections")
