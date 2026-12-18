"""Part 20 round 2: client chart palettes; project and dashboard palettes, value colors.

Revision ID: 0023
Revises: 0022
Create Date: 2026-12-17
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0023"
down_revision: str | None = "0022"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "chart_palettes",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "project_id",
            sa.Integer(),
            sa.ForeignKey("projects.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("colors", sa.JSON(), nullable=False),
        sa.Column("dark_colors", sa.JSON(), nullable=False),
        sa.Column("value_colors", sa.JSON(), nullable=False),
        sa.Column("is_shared", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column(
            "created_by",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.UniqueConstraint("project_id", "name", name="uq_chart_palettes_project_name"),
    )
    op.create_index("ix_chart_palettes_project_id", "chart_palettes", ["project_id"])
    op.add_column(
        "projects",
        sa.Column(
            "palette_id",
            sa.Integer(),
            sa.ForeignKey(
                "chart_palettes.id", ondelete="SET NULL", name="fk_projects_palette_id"
            ),
            nullable=True,
        ),
    )
    op.add_column(
        "dashboards",
        sa.Column(
            "palette_id",
            sa.Integer(),
            sa.ForeignKey(
                "chart_palettes.id", ondelete="SET NULL", name="fk_dashboards_palette_id"
            ),
            nullable=True,
        ),
    )
    op.add_column(
        "dashboards",
        sa.Column("value_colors", sa.JSON(), nullable=False, server_default="{}"),
    )


def downgrade() -> None:
    op.drop_column("dashboards", "value_colors")
    op.drop_column("dashboards", "palette_id")
    op.drop_column("projects", "palette_id")
    op.drop_index("ix_chart_palettes_project_id", table_name="chart_palettes")
    op.drop_table("chart_palettes")
