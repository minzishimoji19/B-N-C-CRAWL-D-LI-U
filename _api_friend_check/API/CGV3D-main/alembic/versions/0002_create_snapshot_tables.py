"""create cgv_source_snapshots and pricing_snapshots tables

Revision ID: 0002_create_snapshot_tables
Revises: 0001_create_pricing_configs
Create Date: 2026-11-23 13:15:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0002_create_snapshot_tables"
down_revision: Union[str, Sequence[str], None] = "0001_create_pricing_configs"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Create immutable cgv_source_snapshots and pricing_snapshots tables."""
    op.create_table(
        "cgv_source_snapshots",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("cinema_id", sa.String(length=64), nullable=False),
        sa.Column("session_id", sa.String(length=64), nullable=False),
        sa.Column("show_date", sa.String(length=32), nullable=False),
        sa.Column("retrieved_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "source_payload_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
        ),
        sa.Column(
            "diagnostics_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_cgv_source_snapshots_showtime_retrieved",
        "cgv_source_snapshots",
        ["cinema_id", "session_id", "show_date", "retrieved_at"],
        unique=False,
    )
    op.create_index(
        "ix_cgv_source_snapshots_retrieved_at",
        "cgv_source_snapshots",
        ["retrieved_at"],
        unique=False,
    )

    op.create_table(
        "pricing_snapshots",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("source_snapshot_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("pricing_version", sa.Integer(), nullable=False),
        sa.Column("pricing_model", sa.String(length=32), nullable=False),
        sa.Column("currency", sa.String(length=8), nullable=False),
        sa.Column("source_type", sa.String(length=32), nullable=False),
        sa.Column(
            "applied_deltas_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
        ),
        sa.Column(
            "pricing_result_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
        ),
        sa.Column(
            "diagnostics_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
        ),
        sa.Column("pricing_calculated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(
            ["source_snapshot_id"],
            ["cgv_source_snapshots.id"],
            name="fk_pricing_snapshots_source_snapshot_id",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["pricing_version"],
            ["pricing_configs.pricing_version"],
            name="fk_pricing_snapshots_pricing_version",
            ondelete="RESTRICT",
        ),
        sa.CheckConstraint(
            "pricing_version >= 1", name="ck_pricing_snapshots_version_positive"
        ),
        sa.CheckConstraint(
            "pricing_model = 'DELTA'", name="ck_pricing_snapshots_model_delta"
        ),
        sa.CheckConstraint("currency = 'VND'", name="ck_pricing_snapshots_currency_vnd"),
        sa.CheckConstraint(
            "source_type IN ('CGV_FETCH', 'PRICING_REFRESH')",
            name="ck_pricing_snapshots_source_type",
        ),
    )
    op.create_index(
        "ix_pricing_snapshots_source_latest",
        "pricing_snapshots",
        ["source_snapshot_id", "pricing_calculated_at", "created_at"],
        unique=False,
    )
    op.create_index(
        "ix_pricing_snapshots_source_version",
        "pricing_snapshots",
        ["source_snapshot_id", "pricing_version"],
        unique=False,
    )
    op.create_index(
        "ix_pricing_snapshots_pricing_version",
        "pricing_snapshots",
        ["pricing_version"],
        unique=False,
    )


def downgrade() -> None:
    """Drop pricing_snapshots and cgv_source_snapshots tables."""
    op.drop_index("ix_pricing_snapshots_pricing_version", table_name="pricing_snapshots")
    op.drop_index("ix_pricing_snapshots_source_version", table_name="pricing_snapshots")
    op.drop_index("ix_pricing_snapshots_source_latest", table_name="pricing_snapshots")
    op.drop_table("pricing_snapshots")

    op.drop_index("ix_cgv_source_snapshots_retrieved_at", table_name="cgv_source_snapshots")
    op.drop_index(
        "ix_cgv_source_snapshots_showtime_retrieved",
        table_name="cgv_source_snapshots",
    )
    op.drop_table("cgv_source_snapshots")
