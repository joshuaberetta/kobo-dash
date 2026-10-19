"""dashboard sources; a project row per dashboard owner

Revision ID: 0007
Revises: 0006

Each dashboard's project becomes its `main` source, and dashboards.project_id and
asset_uid go (plans/datasets-plan.md, step 1). A project row is now per (server, asset,
dashboard owner): every existing row already has one owner, so the new key holds.
"""

import sqlalchemy as sa
from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "dashboard_sources",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("dashboard_id", sa.BigInteger(), nullable=False),
        sa.Column("alias", sa.String(length=40), nullable=False),
        sa.Column("project_id", sa.BigInteger(), nullable=False),
        sa.Column("position", sa.Integer(), server_default="0", nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["dashboard_id"], ["dashboards.id"]),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("dashboard_id", "alias"),
    )
    op.create_index(
        op.f("ix_dashboard_sources_dashboard_id"),
        "dashboard_sources",
        ["dashboard_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_dashboard_sources_project_id"), "dashboard_sources", ["project_id"], unique=False
    )
    op.execute(
        "INSERT INTO dashboard_sources (dashboard_id, alias, project_id, position) "
        "SELECT id, 'main', project_id, 0 FROM dashboards WHERE project_id IS NOT NULL"
    )
    op.drop_constraint("dashboards_project_id_fkey", "dashboards", type_="foreignkey")
    op.drop_index(op.f("ix_dashboards_project_id"), table_name="dashboards")
    op.drop_column("dashboards", "project_id")
    op.drop_column("dashboards", "asset_uid")

    op.drop_constraint("projects_server_asset_uid_key", "projects", type_="unique")
    op.create_unique_constraint(
        "projects_server_asset_uid_owner_id_key", "projects", ["server", "asset_uid", "owner_id"]
    )
    op.add_column(
        "projects", sa.Column("not_manager_since", sa.DateTime(timezone=True), nullable=True)
    )


def downgrade() -> None:
    op.drop_column("projects", "not_manager_since")
    op.drop_constraint("projects_server_asset_uid_owner_id_key", "projects", type_="unique")
    # Fails if two owners now have rows for one project; delete one first.
    op.create_unique_constraint(
        "projects_server_asset_uid_key", "projects", ["server", "asset_uid"]
    )

    op.add_column("dashboards", sa.Column("asset_uid", sa.String(length=64), nullable=True))
    op.add_column("dashboards", sa.Column("project_id", sa.BigInteger(), nullable=True))
    op.create_index(op.f("ix_dashboards_project_id"), "dashboards", ["project_id"], unique=False)
    op.create_foreign_key(
        "dashboards_project_id_fkey", "dashboards", "projects", ["project_id"], ["id"]
    )
    # Each dashboard keeps its first source; any others are lost.
    op.execute(
        "UPDATE dashboards d SET project_id = s.project_id, asset_uid = p.asset_uid "
        "FROM (SELECT DISTINCT ON (dashboard_id) dashboard_id, project_id "
        "      FROM dashboard_sources ORDER BY dashboard_id, position, id) s "
        "JOIN projects p ON p.id = s.project_id WHERE d.id = s.dashboard_id"
    )
    op.execute("UPDATE dashboards SET asset_uid = '' WHERE asset_uid IS NULL")
    op.alter_column("dashboards", "asset_uid", nullable=False)
    op.drop_index(op.f("ix_dashboard_sources_project_id"), table_name="dashboard_sources")
    op.drop_index(op.f("ix_dashboard_sources_dashboard_id"), table_name="dashboard_sources")
    op.drop_table("dashboard_sources")
