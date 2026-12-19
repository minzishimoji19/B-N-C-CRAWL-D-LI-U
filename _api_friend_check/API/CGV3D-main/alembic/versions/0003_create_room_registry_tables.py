"""create room registry and 3d model metadata tables

Revision ID: 0003_create_room_registry_tables
Revises: 0002_create_snapshot_tables
Create Date: 2026-11-23 15:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0003_create_room_registry_tables"
down_revision: Union[str, Sequence[str], None] = "0002_create_snapshot_tables"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Create Room Registry, 3D Model metadata, anchor, mapping, publication, and snapshot room context tables."""
    # 1. cinema_rooms
    op.create_table(
        "cinema_rooms",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("cinema_id", sa.String(length=64), nullable=False),
        sa.Column("room_code", sa.String(length=64), nullable=False),
        sa.Column("display_name", sa.String(length=128), nullable=False),
        sa.Column("cgv_room_label", sa.String(length=128), nullable=False),
        sa.Column("screen_type", sa.String(length=32), server_default="STANDARD", nullable=False),
        sa.Column("total_physical_seats", sa.Integer(), nullable=True),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("metadata_json", postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'{}'::jsonb"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("cinema_id", "room_code", name="uq_cinema_rooms_cinema_room_code"),
        sa.UniqueConstraint("cinema_id", "cgv_room_label", name="uq_cinema_rooms_cinema_cgv_label"),
        sa.CheckConstraint(
            "total_physical_seats IS NULL OR total_physical_seats > 0",
            name="ck_cinema_rooms_total_seats_positive",
        ),
        sa.CheckConstraint(
            "screen_type IN ('STANDARD', 'IMAX', '4DX', 'GOLD_CLASS', 'STARIUM', 'LAMOUR', 'PREMIUM')",
            name="ck_cinema_rooms_screen_type",
        ),
    )
    op.create_index("ix_cinema_rooms_active", "cinema_rooms", ["is_active"], unique=False)

    # 2. room_models
    op.create_table(
        "room_models",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("room_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(
            ["room_id"],
            ["cinema_rooms.id"],
            name="fk_room_models_room_id",
            ondelete="RESTRICT",
        ),
        sa.UniqueConstraint("room_id", name="uq_room_models_room_id"),
        sa.UniqueConstraint("id", "room_id", name="uq_room_models_id_room"),
    )

    # 3. room_model_versions
    op.create_table(
        "room_model_versions",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("room_model_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("room_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("version_number", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=32), server_default="DRAFT", nullable=False),
        sa.Column("asset_uri", sa.String(length=512), nullable=False),
        sa.Column("asset_format", sa.String(length=16), server_default="GLB", nullable=False),
        sa.Column("asset_file_size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("asset_sha256", sa.String(length=64), nullable=False),
        sa.Column("coordinate_system", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("geometry_metadata_json", postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'{}'::jsonb"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("validated_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(
            ["room_model_id", "room_id"],
            ["room_models.id", "room_models.room_id"],
            name="fk_room_model_versions_model_room",
            ondelete="RESTRICT",
        ),
        sa.UniqueConstraint("room_model_id", "version_number", name="uq_room_model_versions_model_version"),
        sa.UniqueConstraint("id", "room_id", name="uq_room_model_versions_id_room"),
        sa.CheckConstraint("version_number >= 1", name="ck_room_model_versions_version_positive"),
        sa.CheckConstraint("asset_file_size_bytes > 0", name="ck_room_model_versions_file_size_positive"),
        sa.CheckConstraint("asset_format = 'GLB'", name="ck_room_model_versions_format"),
        sa.CheckConstraint(
            "status IN ('DRAFT', 'VALIDATED', 'REJECTED', 'DEPRECATED')",
            name="ck_room_model_versions_status",
        ),
        sa.CheckConstraint(
            "((status IN ('VALIDATED', 'DEPRECATED') AND validated_at IS NOT NULL) OR "
            "(status IN ('DRAFT', 'REJECTED') AND validated_at IS NULL))",
            name="ck_room_model_versions_validated_timestamp",
        ),
    )
    op.create_index("ix_room_model_versions_status", "room_model_versions", ["status"], unique=False)

    # 4. room_seat_anchors
    op.create_table(
        "room_seat_anchors",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("model_version_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("anchor_key", sa.String(length=64), nullable=False),
        sa.Column("row_label", sa.String(length=16), nullable=False),
        sa.Column("seat_label", sa.String(length=16), nullable=False),
        sa.Column("position_x", postgresql.DOUBLE_PRECISION(), nullable=False),
        sa.Column("position_y", postgresql.DOUBLE_PRECISION(), nullable=False),
        sa.Column("position_z", postgresql.DOUBLE_PRECISION(), nullable=False),
        sa.Column("rotation_quaternion_x", postgresql.DOUBLE_PRECISION(), server_default=sa.text("0.0"), nullable=False),
        sa.Column("rotation_quaternion_y", postgresql.DOUBLE_PRECISION(), server_default=sa.text("0.0"), nullable=False),
        sa.Column("rotation_quaternion_z", postgresql.DOUBLE_PRECISION(), server_default=sa.text("0.0"), nullable=False),
        sa.Column("rotation_quaternion_w", postgresql.DOUBLE_PRECISION(), server_default=sa.text("1.0"), nullable=False),
        sa.Column("seat_type_hint", sa.String(length=32), server_default="STANDARD", nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("metadata_json", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(
            ["model_version_id"],
            ["room_model_versions.id"],
            name="fk_room_seat_anchors_model_version_id",
            ondelete="RESTRICT",
        ),
        sa.UniqueConstraint("id", "model_version_id", name="uq_room_seat_anchors_id_version"),
        sa.UniqueConstraint("model_version_id", "anchor_key", name="uq_room_seat_anchors_version_key"),
        sa.UniqueConstraint("model_version_id", "row_label", "seat_label", name="uq_room_seat_anchors_version_row_seat"),
        sa.CheckConstraint(
            "seat_type_hint IN ('STANDARD', 'VIP', 'SWEET_BOX', 'UNKNOWN')",
            name="ck_room_seat_anchors_seat_type_hint",
        ),
        sa.CheckConstraint(
            "(rotation_quaternion_x^2 + rotation_quaternion_y^2 + rotation_quaternion_z^2 + rotation_quaternion_w^2) BETWEEN 0.98 AND 1.02",
            name="ck_room_seat_anchors_quaternion_normalized",
        ),
    )
    op.create_index(
        "ix_room_seat_anchors_version_active",
        "room_seat_anchors",
        ["model_version_id", "is_active"],
        unique=False,
    )

    # 5. room_seat_mappings
    op.create_table(
        "room_seat_mappings",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("model_version_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("anchor_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("cgv_areacode", sa.String(length=64), nullable=False),
        sa.Column("cgv_row_label", sa.String(length=16), nullable=False),
        sa.Column("cgv_seat_number", sa.String(length=16), nullable=False),
        sa.Column("couple_code", sa.String(length=32), nullable=True),
        sa.Column("mapping_confidence", sa.String(length=32), server_default="VERIFIED", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(
            ["model_version_id"],
            ["room_model_versions.id"],
            name="fk_room_seat_mappings_model_version_id",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["anchor_id", "model_version_id"],
            ["room_seat_anchors.id", "room_seat_anchors.model_version_id"],
            name="fk_room_seat_mappings_anchor_version",
            ondelete="RESTRICT",
        ),
        sa.UniqueConstraint("model_version_id", "anchor_id", name="uq_room_seat_mappings_version_anchor"),
        sa.UniqueConstraint("model_version_id", "cgv_areacode", name="uq_room_seat_mappings_version_areacode"),
        sa.CheckConstraint(
            "mapping_confidence IN ('VERIFIED', 'MANUAL', 'CANDIDATE')",
            name="ck_room_seat_mappings_confidence",
        ),
    )
    op.create_index("ix_room_seat_mappings_areacode", "room_seat_mappings", ["cgv_areacode"], unique=False)
    op.create_index(
        "ix_room_seat_mappings_couple_code",
        "room_seat_mappings",
        ["model_version_id", "couple_code"],
        unique=False,
        postgresql_where=sa.text("couple_code IS NOT NULL"),
    )

    # 6. room_model_publications
    op.create_table(
        "room_model_publications",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("room_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("model_version_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("is_current", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("published_by", sa.String(length=128), nullable=False),
        sa.Column("publication_reason", sa.String(length=256), nullable=False),
        sa.Column("validation_summary_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("effective_from", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("effective_to", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(
            ["room_id"],
            ["cinema_rooms.id"],
            name="fk_room_model_publications_room_id",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["model_version_id", "room_id"],
            ["room_model_versions.id", "room_model_versions.room_id"],
            name="fk_room_model_publications_version_room",
            ondelete="RESTRICT",
        ),
        sa.CheckConstraint(
            "((is_current = true AND effective_to IS NULL) OR (is_current = false AND effective_to IS NOT NULL))",
            name="ck_room_model_publications_current_status",
        ),
        sa.CheckConstraint(
            "(effective_to IS NULL OR effective_to >= effective_from)",
            name="ck_room_model_publications_effective_dates",
        ),
    )
    op.create_index(
        "ix_room_model_publications_single_current",
        "room_model_publications",
        ["room_id"],
        unique=True,
        postgresql_where=sa.text("is_current = true"),
    )
    op.create_index(
        "ix_room_model_publications_version_room",
        "room_model_publications",
        ["model_version_id", "room_id"],
        unique=False,
    )
    op.create_index(
        "ix_room_model_publications_room_effective",
        "room_model_publications",
        ["room_id", "effective_from"],
        unique=False,
    )

    # 7. snapshot_room_contexts
    op.create_table(
        "snapshot_room_contexts",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("source_snapshot_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("cinema_id", sa.String(length=64), nullable=False),
        sa.Column("session_id", sa.String(length=64), nullable=False),
        sa.Column("show_date", sa.String(length=32), nullable=False),
        sa.Column("cgv_room_label", sa.String(length=128), nullable=True),
        sa.Column("resolved_room_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("resolved_model_version_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("publication_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("resolution_status", sa.String(length=32), server_default="UNRESOLVED", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(
            ["source_snapshot_id"],
            ["cgv_source_snapshots.id"],
            name="fk_snapshot_room_contexts_source_snapshot_id",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["resolved_room_id"],
            ["cinema_rooms.id"],
            name="fk_snapshot_room_contexts_resolved_room_id",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["resolved_model_version_id"],
            ["room_model_versions.id"],
            name="fk_snapshot_room_contexts_model_version_id",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["publication_id"],
            ["room_model_publications.id"],
            name="fk_snapshot_room_contexts_publication_id",
            ondelete="RESTRICT",
        ),
        sa.UniqueConstraint("source_snapshot_id", name="uq_snapshot_room_contexts_snapshot_id"),
        sa.CheckConstraint(
            "resolution_status IN ('RESOLVED', 'UNRESOLVED', 'AMBIGUOUS', 'UNREGISTERED')",
            name="ck_snapshot_room_contexts_status",
        ),
        sa.CheckConstraint(
            "((resolution_status = 'RESOLVED' AND resolved_room_id IS NOT NULL AND cgv_room_label IS NOT NULL) OR "
            "(resolution_status != 'RESOLVED' AND resolved_room_id IS NULL AND resolved_model_version_id IS NULL AND publication_id IS NULL))",
            name="ck_snapshot_room_contexts_resolution_consistency",
        ),
        sa.CheckConstraint(
            "(publication_id IS NULL OR (resolved_model_version_id IS NOT NULL AND resolved_room_id IS NOT NULL))",
            name="ck_snapshot_room_contexts_model_binding",
        ),
    )
    op.create_index(
        "ix_snapshot_room_contexts_showtime",
        "snapshot_room_contexts",
        ["cinema_id", "session_id", "show_date"],
        unique=False,
    )
    op.create_index(
        "ix_snapshot_room_contexts_resolved_room",
        "snapshot_room_contexts",
        ["resolved_room_id"],
        unique=False,
        postgresql_where=sa.text("resolved_room_id IS NOT NULL"),
    )


def downgrade() -> None:
    """Drop Room Registry, 3D Model metadata, anchor, mapping, publication, and snapshot room context tables."""
    # 7. snapshot_room_contexts
    op.drop_index("ix_snapshot_room_contexts_resolved_room", table_name="snapshot_room_contexts")
    op.drop_index("ix_snapshot_room_contexts_showtime", table_name="snapshot_room_contexts")
    op.drop_table("snapshot_room_contexts")

    # 6. room_model_publications
    op.drop_index("ix_room_model_publications_room_effective", table_name="room_model_publications")
    op.drop_index("ix_room_model_publications_version_room", table_name="room_model_publications")
    op.drop_index("ix_room_model_publications_single_current", table_name="room_model_publications")
    op.drop_table("room_model_publications")

    # 5. room_seat_mappings
    op.drop_index("ix_room_seat_mappings_couple_code", table_name="room_seat_mappings")
    op.drop_index("ix_room_seat_mappings_areacode", table_name="room_seat_mappings")
    op.drop_table("room_seat_mappings")

    # 4. room_seat_anchors
    op.drop_index("ix_room_seat_anchors_version_active", table_name="room_seat_anchors")
    op.drop_table("room_seat_anchors")

    # 3. room_model_versions
    op.drop_index("ix_room_model_versions_status", table_name="room_model_versions")
    op.drop_table("room_model_versions")

    # 2. room_models
    op.drop_table("room_models")

    # 1. cinema_rooms
    op.drop_index("ix_cinema_rooms_active", table_name="cinema_rooms")
    op.drop_table("cinema_rooms")
