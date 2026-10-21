"""uploaded tables, and tables as dashboard sources

Revision ID: 0008
Revises: 0007

plans/datasets-plan.md step 4: an owner's library of tables (tables.py); a dashboard
source is a project or a table, never both.
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "tables",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("owner_id", sa.BigInteger(), nullable=False),
        sa.Column("key", sa.String(length=40), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("columns", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("version", sa.Integer(), server_default="1", nullable=False),
        sa.Column("row_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["owner_id"], ["owners.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("owner_id", "key"),
    )
    op.create_index(op.f("ix_tables_owner_id"), "tables", ["owner_id"], unique=False)
    op.create_table(
        "table_rows",
        sa.Column("table_id", sa.BigInteger(), nullable=False),
        sa.Column("n", sa.Integer(), nullable=False),
        sa.Column("data", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.ForeignKeyConstraint(["table_id"], ["tables.id"]),
        sa.PrimaryKeyConstraint("table_id", "n"),
    )
    op.alter_column("dashboard_sources", "project_id", existing_type=sa.BigInteger(), nullable=True)
    op.add_column("dashboard_sources", sa.Column("table_id", sa.BigInteger(), nullable=True))
    op.create_index(
        op.f("ix_dashboard_sources_table_id"), "dashboard_sources", ["table_id"], unique=False
    )
    op.create_foreign_key(
        "dashboard_sources_table_id_fkey", "dashboard_sources", "tables", ["table_id"], ["id"]
    )
    op.create_check_constraint(
        "one_source", "dashboard_sources", "(project_id IS NULL) <> (table_id IS NULL)"
    )


def downgrade() -> None:
    # Table sources go with the tables.
    op.execute("DELETE FROM dashboard_sources WHERE table_id IS NOT NULL")
    op.drop_constraint("one_source", "dashboard_sources", type_="check")
    op.drop_constraint("dashboard_sources_table_id_fkey", "dashboard_sources", type_="foreignkey")
    op.drop_index(op.f("ix_dashboard_sources_table_id"), table_name="dashboard_sources")
    op.drop_column("dashboard_sources", "table_id")
    op.alter_column(
        "dashboard_sources", "project_id", existing_type=sa.BigInteger(), nullable=False
    )
    op.drop_table("table_rows")
    op.drop_index(op.f("ix_tables_owner_id"), table_name="tables")
    op.drop_table("tables")
