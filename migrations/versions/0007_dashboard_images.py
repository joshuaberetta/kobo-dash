"""dashboard images (plans/story-plan.md, step 6)

Revision ID: 0007_images
Revises: 0006

The evidence and datasets branches also add a 0007: whichever merges second re-points
its down_revision to the other's head, so Alembic keeps one head.
"""

import sqlalchemy as sa
from alembic import op

revision = "0007_images"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "dashboard_images",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("dashboard_id", sa.BigInteger(), nullable=False),
        sa.Column("key", sa.String(length=40), nullable=False),
        sa.Column("mime", sa.String(length=20), nullable=False),
        sa.Column("width", sa.Integer(), nullable=False),
        sa.Column("height", sa.Integer(), nullable=False),
        sa.Column("size", sa.Integer(), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("data", sa.LargeBinary(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["dashboard_id"], ["dashboards.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("dashboard_id", "key"),
    )
    op.create_index(op.f("ix_dashboard_images_dashboard_id"), "dashboard_images", ["dashboard_id"])


def downgrade() -> None:
    op.drop_index(op.f("ix_dashboard_images_dashboard_id"), table_name="dashboard_images")
    op.drop_table("dashboard_images")
