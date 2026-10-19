"""narrative publications

Revision ID: 0008_narratives
Revises: 0007_evidence
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0008_narratives"
down_revision = "0007_evidence"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "narrative_publications",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("dashboard_id", sa.BigInteger(), nullable=False),
        sa.Column("widget_id", sa.String(length=40), nullable=False),
        sa.Column("spec_revision_id", sa.BigInteger(), nullable=False),
        sa.Column(
            "snapshot",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default="{}",
            nullable=False,
        ),
        sa.Column("data_version", sa.BigInteger(), server_default="0", nullable=False),
        sa.Column("published_by", sa.String(length=16), nullable=False),
        sa.Column(
            "published_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("withdrawn_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["dashboard_id"], ["dashboards.id"]),
        sa.ForeignKeyConstraint(["spec_revision_id"], ["spec_revisions.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_narrative_publications_dashboard_id"),
        "narrative_publications",
        ["dashboard_id"],
        unique=False,
    )
    op.create_table(
        "narrative_citations",
        sa.Column("publication_id", sa.BigInteger(), nullable=False),
        sa.Column("finding_id", sa.BigInteger(), nullable=False),
        sa.ForeignKeyConstraint(
            ["publication_id"], ["narrative_publications.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(["finding_id"], ["evidence_findings.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("publication_id", "finding_id"),
    )
    op.create_index(
        op.f("ix_narrative_citations_finding_id"),
        "narrative_citations",
        ["finding_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_narrative_citations_finding_id"), table_name="narrative_citations")
    op.drop_table("narrative_citations")
    op.drop_index(
        op.f("ix_narrative_publications_dashboard_id"), table_name="narrative_publications"
    )
    op.drop_table("narrative_publications")
