"""create pricing_configs table

Revision ID: 0001_create_pricing_configs
Revises: 
Create Date: 2026-11-23 12:50:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = "0001_create_pricing_configs"
down_revision: Union[str, Sequence[str], None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Create pricing_configs table with single-active partial unique index."""
    op.create_table(
        "pricing_configs",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("pricing_version", sa.Integer(), nullable=False),
        sa.Column("pricing_model", sa.String(length=32), nullable=False),
        sa.Column("currency", sa.String(length=8), nullable=False),
        sa.Column("standard_delta_vnd", sa.Integer(), nullable=False),
        sa.Column("vip_delta_vnd", sa.Integer(), nullable=False),
        sa.Column("sweet_box_delta_vnd", sa.Integer(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("effective_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("pricing_version", name="uq_pricing_configs_pricing_version"),
        sa.CheckConstraint(
            "pricing_version >= 1", name="ck_pricing_configs_version_positive"
        ),
        sa.CheckConstraint(
            "pricing_model = 'DELTA'", name="ck_pricing_configs_model_delta"
        ),
        sa.CheckConstraint("currency = 'VND'", name="ck_pricing_configs_currency_vnd"),
    )
    op.create_index(
        "ix_pricing_configs_single_active",
        "pricing_configs",
        ["is_active"],
        unique=True,
        postgresql_where=sa.text("is_active = true"),
    )


def downgrade() -> None:
    """Drop pricing_configs table and its partial unique index."""
    op.drop_index("ix_pricing_configs_single_active", table_name="pricing_configs")
    op.drop_table("pricing_configs")
