"""create cgv room mappings table and backfill legacy cinema rooms

Revision ID: 0004_create_cgv_room_mappings_table
Revises: 0003_create_room_registry_tables
Create Date: 2026-11-23 17:30:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0004_create_cgv_room_mappings_table"
down_revision: Union[str, Sequence[str], None] = "0003_create_room_registry_tables"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Create cgv_room_mappings table, enforce composite cinema FK, and backfill existing rooms with collision detection."""
    # 0. Widen alembic_version.version_num to VARCHAR(64) to support revision IDs > 32 chars
    op.alter_column("alembic_version", "version_num", type_=sa.String(64))

    # 1. Add composite unique constraint on cinema_rooms(id, cinema_id)
    # Required for composite foreign key (room_id, cinema_id) REFERENCES cinema_rooms(id, cinema_id)
    op.create_unique_constraint(
        "uq_cinema_rooms_id_cinema_id",
        "cinema_rooms",
        ["id", "cinema_id"],
    )

    # 2. Create cgv_room_mappings table
    op.create_table(
        "cgv_room_mappings",
        sa.Column("id", postgresql.UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("cinema_id", sa.String(length=64), nullable=False),
        sa.Column("raw_cgv_room_label", sa.String(length=128), nullable=False),
        sa.Column("normalized_cgv_room_label", sa.String(length=128), nullable=False),
        sa.Column("room_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("mapping_type", sa.String(length=32), server_default="EXACT_AUTO", nullable=False),
        sa.Column("status", sa.String(length=32), server_default="ACTIVE", nullable=False),
        sa.Column("confidence_score", postgresql.DOUBLE_PRECISION(), server_default="1.0", nullable=False),
        sa.Column("verified_by", sa.String(length=128), nullable=True),
        sa.Column("verified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("metadata_json", postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'{}'::jsonb"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(
            ["room_id", "cinema_id"],
            ["cinema_rooms.id", "cinema_rooms.cinema_id"],
            name="fk_cgv_room_mappings_room_cinema",
            ondelete="RESTRICT",
        ),
        sa.CheckConstraint(
            "mapping_type IN ('EXACT_AUTO', 'MANUAL_VERIFIED', 'ALIAS', 'SYSTEM_MIGRATED')",
            name="ck_cgv_room_mappings_type",
        ),
        sa.CheckConstraint(
            "status IN ('ACTIVE', 'CONFLICT', 'DEPRECATED', 'SUSPENDED')",
            name="ck_cgv_room_mappings_status",
        ),
        sa.CheckConstraint(
            "confidence_score >= 0.0 AND confidence_score <= 1.0",
            name="ck_cgv_room_mappings_confidence",
        ),
    )

    # 3. Deterministic backfill of existing cinema_rooms into cgv_room_mappings
    # Migration-local conservative normalization: whitespace collapse + case-folding.
    # Note: Full Unicode Vietnamese normalization engine will be introduced in Sprint 1B.3.2.
    # Collision detection: if multiple existing room records in the same cinema collapse to the
    # same normalized token, mark ALL colliding records as 'CONFLICT' (and confidence=0.5)
    # so that the partial active unique index will not be violated.
    # Non-colliding records are migrated with status = 'ACTIVE' and confidence = 1.0.
    op.execute(
        sa.text("""
        WITH normalized_source AS (
            SELECT
                id AS room_id,
                cinema_id,
                cgv_room_label AS raw_cgv_room_label,
                regexp_replace(lower(trim(cgv_room_label)), '\\s+', ' ', 'g') AS normalized_cgv_room_label,
                COUNT(*) OVER (
                    PARTITION BY cinema_id, regexp_replace(lower(trim(cgv_room_label)), '\\s+', ' ', 'g')
                ) AS collision_count
            FROM cinema_rooms
        )
        INSERT INTO cgv_room_mappings (
            id,
            cinema_id,
            raw_cgv_room_label,
            normalized_cgv_room_label,
            room_id,
            mapping_type,
            status,
            confidence_score,
            verified_by,
            verified_at,
            notes,
            metadata_json,
            created_at,
            updated_at
        )
        SELECT
            gen_random_uuid(),
            cinema_id,
            raw_cgv_room_label,
            normalized_cgv_room_label,
            room_id,
            'SYSTEM_MIGRATED',
            CASE
                WHEN collision_count > 1 THEN 'CONFLICT'
                ELSE 'ACTIVE'
            END,
            CASE
                WHEN collision_count > 1 THEN 0.5
                ELSE 1.0
            END,
            'system_migration_0004',
            NOW(),
            CASE
                WHEN collision_count > 1 THEN 'Collision detected during migration 0004 backfill; marked CONFLICT for administrative review'
                ELSE 'Auto-migrated from cinema_rooms'
            END,
            '{"migration": "0004_create_cgv_room_mappings_table", "legacy_source": "cinema_rooms"}'::jsonb,
            NOW(),
            NOW()
        FROM normalized_source;
        """)
    )

    # 4. Create indexes after backfill
    # Partial unique index: At most one ACTIVE mapping per normalized label per cinema
    op.create_index(
        "uq_cgv_room_mappings_active_label",
        "cgv_room_mappings",
        ["cinema_id", "normalized_cgv_room_label"],
        unique=True,
        postgresql_where=sa.text("status = 'ACTIVE'"),
    )
    op.create_index(
        "ix_cgv_room_mappings_room_id",
        "cgv_room_mappings",
        ["room_id"],
        unique=False,
    )
    op.create_index(
        "ix_cgv_room_mappings_cinema_status",
        "cgv_room_mappings",
        ["cinema_id", "status"],
        unique=False,
    )


def downgrade() -> None:
    """Drop cgv_room_mappings table, indices, and composite unique constraint on cinema_rooms."""
    op.drop_index("ix_cgv_room_mappings_cinema_status", table_name="cgv_room_mappings")
    op.drop_index("ix_cgv_room_mappings_room_id", table_name="cgv_room_mappings")
    op.drop_index("uq_cgv_room_mappings_active_label", table_name="cgv_room_mappings")
    op.drop_table("cgv_room_mappings")
    op.drop_constraint("uq_cinema_rooms_id_cinema_id", "cinema_rooms", type_="unique")
