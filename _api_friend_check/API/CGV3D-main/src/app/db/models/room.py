"""SQLAlchemy 2.x declarative ORM models for Room Registry and 3D Model infrastructure."""

from datetime import datetime, timezone
from typing import Any
import uuid

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    Double,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class CinemaRoomRecord(Base):
    """Physical screening auditorium within a cinema complex."""

    __tablename__ = "cinema_rooms"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    cinema_id: Mapped[str] = mapped_column(String(64), nullable=False)
    room_code: Mapped[str] = mapped_column(String(64), nullable=False)
    display_name: Mapped[str] = mapped_column(String(128), nullable=False)
    cgv_room_label: Mapped[str] = mapped_column(String(128), nullable=False)
    screen_type: Mapped[str] = mapped_column(
        String(32), nullable=False, default="STANDARD"
    )
    total_physical_seats: Mapped[int | None] = mapped_column(
        Integer, nullable=True
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True
    )
    metadata_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        server_default=func.now(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        server_default=func.now(),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    # Relationships
    model: Mapped["RoomModelRecord | None"] = relationship(
        "RoomModelRecord",
        back_populates="room",
        uselist=False,
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    publications: Mapped[list["RoomModelPublicationRecord"]] = relationship(
        "RoomModelPublicationRecord",
        back_populates="room",
        passive_deletes=True,
    )
    mappings: Mapped[list["CGVRoomMappingRecord"]] = relationship(
        "CGVRoomMappingRecord",
        back_populates="room",
        passive_deletes=True,
        foreign_keys="[CGVRoomMappingRecord.room_id, CGVRoomMappingRecord.cinema_id]",
    )

    __table_args__ = (
        UniqueConstraint("cinema_id", "room_code", name="uq_cinema_rooms_cinema_room_code"),
        UniqueConstraint("cinema_id", "cgv_room_label", name="uq_cinema_rooms_cinema_cgv_label"),
        UniqueConstraint("id", "cinema_id", name="uq_cinema_rooms_id_cinema_id"),
        CheckConstraint(
            "total_physical_seats IS NULL OR total_physical_seats > 0",
            name="ck_cinema_rooms_total_seats_positive",
        ),
        CheckConstraint(
            "screen_type IN ('STANDARD', 'IMAX', '4DX', 'GOLD_CLASS', 'STARIUM', 'LAMOUR', 'PREMIUM')",
            name="ck_cinema_rooms_screen_type",
        ),
        Index("ix_cinema_rooms_active", "is_active"),
    )


class RoomModelRecord(Base):
    """Logical 3D digital twin container for a physical screening room."""

    __tablename__ = "room_models"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    room_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("cinema_rooms.id", ondelete="RESTRICT"),
        nullable=False,
    )
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        server_default=func.now(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        server_default=func.now(),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    # Relationships
    room: Mapped[CinemaRoomRecord] = relationship(
        "CinemaRoomRecord",
        back_populates="model",
    )
    versions: Mapped[list["RoomModelVersionRecord"]] = relationship(
        "RoomModelVersionRecord",
        back_populates="room_model",
        passive_deletes=True,
        foreign_keys="[RoomModelVersionRecord.room_model_id, RoomModelVersionRecord.room_id]",
    )

    __table_args__ = (
        UniqueConstraint("room_id", name="uq_room_models_room_id"),
        UniqueConstraint("id", "room_id", name="uq_room_models_id_room"),
    )


class RoomModelVersionRecord(Base):
    """Immutable version of a room's 3D geometry asset, coordinate system, and anchors."""

    __tablename__ = "room_model_versions"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    room_model_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    room_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="DRAFT"
    )
    asset_uri: Mapped[str] = mapped_column(String(512), nullable=False)
    asset_format: Mapped[str] = mapped_column(
        String(16), nullable=False, default="GLB"
    )
    asset_file_size_bytes: Mapped[int] = mapped_column(
        BigInteger, nullable=False
    )
    asset_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    coordinate_system: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False
    )
    geometry_metadata_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        server_default=func.now(),
    )
    validated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    # Relationships
    room_model: Mapped[RoomModelRecord] = relationship(
        "RoomModelRecord",
        back_populates="versions",
        foreign_keys="[RoomModelVersionRecord.room_model_id, RoomModelVersionRecord.room_id]",
    )
    anchors: Mapped[list["RoomSeatAnchorRecord"]] = relationship(
        "RoomSeatAnchorRecord",
        back_populates="model_version",
        passive_deletes=True,
    )
    mappings: Mapped[list["RoomSeatMappingRecord"]] = relationship(
        "RoomSeatMappingRecord",
        back_populates="model_version",
        passive_deletes=True,
        foreign_keys="[RoomSeatMappingRecord.model_version_id]",
    )
    publications: Mapped[list["RoomModelPublicationRecord"]] = relationship(
        "RoomModelPublicationRecord",
        back_populates="model_version",
        passive_deletes=True,
        foreign_keys="[RoomModelPublicationRecord.model_version_id, RoomModelPublicationRecord.room_id]",
        overlaps="publications",
    )

    __table_args__ = (
        ForeignKeyConstraint(
            ["room_model_id", "room_id"],
            ["room_models.id", "room_models.room_id"],
            name="fk_room_model_versions_model_room",
            ondelete="RESTRICT",
        ),
        UniqueConstraint(
            "room_model_id", "version_number", name="uq_room_model_versions_model_version"
        ),
        UniqueConstraint(
            "id", "room_id", name="uq_room_model_versions_id_room"
        ),
        CheckConstraint(
            "version_number >= 1", name="ck_room_model_versions_version_positive"
        ),
        CheckConstraint(
            "asset_file_size_bytes > 0", name="ck_room_model_versions_file_size_positive"
        ),
        CheckConstraint(
            "asset_format = 'GLB'", name="ck_room_model_versions_format"
        ),
        CheckConstraint(
            "status IN ('DRAFT', 'VALIDATED', 'REJECTED', 'DEPRECATED')",
            name="ck_room_model_versions_status",
        ),
        CheckConstraint(
            "((status IN ('VALIDATED', 'DEPRECATED') AND validated_at IS NOT NULL) OR "
            "(status IN ('DRAFT', 'REJECTED') AND validated_at IS NULL))",
            name="ck_room_model_versions_validated_timestamp",
        ),
        Index("ix_room_model_versions_status", "status"),
    )


class RoomSeatAnchorRecord(Base):
    """Spatial 3D seat transformation anchor for an individual seat in a specific model version."""

    __tablename__ = "room_seat_anchors"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    model_version_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("room_model_versions.id", ondelete="RESTRICT"),
        nullable=False,
    )
    anchor_key: Mapped[str] = mapped_column(String(64), nullable=False)
    row_label: Mapped[str] = mapped_column(String(16), nullable=False)
    seat_label: Mapped[str] = mapped_column(String(16), nullable=False)
    position_x: Mapped[float] = mapped_column(Double, nullable=False)
    position_y: Mapped[float] = mapped_column(Double, nullable=False)
    position_z: Mapped[float] = mapped_column(Double, nullable=False)
    rotation_quaternion_x: Mapped[float] = mapped_column(
        Double, nullable=False, default=0.0
    )
    rotation_quaternion_y: Mapped[float] = mapped_column(
        Double, nullable=False, default=0.0
    )
    rotation_quaternion_z: Mapped[float] = mapped_column(
        Double, nullable=False, default=0.0
    )
    rotation_quaternion_w: Mapped[float] = mapped_column(
        Double, nullable=False, default=1.0
    )
    seat_type_hint: Mapped[str] = mapped_column(
        String(32), nullable=False, default="STANDARD"
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True
    )
    metadata_json: Mapped[dict[str, Any] | None] = mapped_column(
        JSONB, nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        server_default=func.now(),
    )

    # Relationships
    model_version: Mapped[RoomModelVersionRecord] = relationship(
        "RoomModelVersionRecord",
        back_populates="anchors",
    )
    mappings: Mapped[list["RoomSeatMappingRecord"]] = relationship(
        "RoomSeatMappingRecord",
        back_populates="anchor",
        passive_deletes=True,
        foreign_keys="[RoomSeatMappingRecord.anchor_id, RoomSeatMappingRecord.model_version_id]",
        overlaps="mappings",
    )

    __table_args__ = (
        UniqueConstraint("id", "model_version_id", name="uq_room_seat_anchors_id_version"),
        UniqueConstraint("model_version_id", "anchor_key", name="uq_room_seat_anchors_version_key"),
        UniqueConstraint(
            "model_version_id", "row_label", "seat_label", name="uq_room_seat_anchors_version_row_seat"
        ),
        CheckConstraint(
            "seat_type_hint IN ('STANDARD', 'VIP', 'SWEET_BOX', 'UNKNOWN')",
            name="ck_room_seat_anchors_seat_type_hint",
        ),
        CheckConstraint(
            "(rotation_quaternion_x^2 + rotation_quaternion_y^2 + rotation_quaternion_z^2 + rotation_quaternion_w^2) BETWEEN 0.98 AND 1.02",
            name="ck_room_seat_anchors_quaternion_normalized",
        ),
        Index("ix_room_seat_anchors_version_active", "model_version_id", "is_active"),
    )


class RoomSeatMappingRecord(Base):
    """Binding between a dynamic CGV seat identity (areacode) and a 3D anchor in a model version."""

    __tablename__ = "room_seat_mappings"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    model_version_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("room_model_versions.id", ondelete="RESTRICT"),
        nullable=False,
    )
    anchor_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    cgv_areacode: Mapped[str] = mapped_column(String(64), nullable=False)
    cgv_row_label: Mapped[str] = mapped_column(String(16), nullable=False)
    cgv_seat_number: Mapped[str] = mapped_column(String(16), nullable=False)
    couple_code: Mapped[str | None] = mapped_column(String(32), nullable=True)
    mapping_confidence: Mapped[str] = mapped_column(
        String(32), nullable=False, default="VERIFIED"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        server_default=func.now(),
    )

    # Relationships
    model_version: Mapped[RoomModelVersionRecord] = relationship(
        "RoomModelVersionRecord",
        back_populates="mappings",
        foreign_keys=[model_version_id],
        overlaps="mappings",
    )
    anchor: Mapped[RoomSeatAnchorRecord] = relationship(
        "RoomSeatAnchorRecord",
        back_populates="mappings",
        foreign_keys="[RoomSeatMappingRecord.anchor_id, RoomSeatMappingRecord.model_version_id]",
        overlaps="mappings,model_version",
    )

    __table_args__ = (
        ForeignKeyConstraint(
            ["anchor_id", "model_version_id"],
            ["room_seat_anchors.id", "room_seat_anchors.model_version_id"],
            name="fk_room_seat_mappings_anchor_version",
            ondelete="RESTRICT",
        ),
        UniqueConstraint("model_version_id", "anchor_id", name="uq_room_seat_mappings_version_anchor"),
        UniqueConstraint("model_version_id", "cgv_areacode", name="uq_room_seat_mappings_version_areacode"),
        CheckConstraint(
            "mapping_confidence IN ('VERIFIED', 'MANUAL', 'CANDIDATE')",
            name="ck_room_seat_mappings_confidence",
        ),
        Index("ix_room_seat_mappings_areacode", "cgv_areacode"),
        Index(
            "ix_room_seat_mappings_couple_code",
            "model_version_id",
            "couple_code",
            postgresql_where=text("couple_code IS NOT NULL"),
        ),
    )


class RoomModelPublicationRecord(Base):
    """Publication record governing which model version is currently published for a physical room."""

    __tablename__ = "room_model_publications"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    room_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("cinema_rooms.id", ondelete="RESTRICT"),
        nullable=False,
    )
    model_version_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    is_current: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True
    )
    published_by: Mapped[str] = mapped_column(String(128), nullable=False)
    publication_reason: Mapped[str] = mapped_column(String(256), nullable=False)
    validation_summary_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False
    )
    effective_from: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        server_default=func.now(),
    )
    effective_to: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        server_default=func.now(),
    )

    # Relationships
    room: Mapped[CinemaRoomRecord] = relationship(
        "CinemaRoomRecord",
        back_populates="publications",
        overlaps="publications",
    )
    model_version: Mapped[RoomModelVersionRecord] = relationship(
        "RoomModelVersionRecord",
        back_populates="publications",
        foreign_keys="[RoomModelPublicationRecord.model_version_id, RoomModelPublicationRecord.room_id]",
        overlaps="publications,room",
    )

    __table_args__ = (
        ForeignKeyConstraint(
            ["model_version_id", "room_id"],
            ["room_model_versions.id", "room_model_versions.room_id"],
            name="fk_room_model_publications_version_room",
            ondelete="RESTRICT",
        ),
        Index(
            "ix_room_model_publications_single_current",
            "room_id",
            unique=True,
            postgresql_where=text("is_current = true"),
        ),
        CheckConstraint(
            "((is_current = true AND effective_to IS NULL) OR (is_current = false AND effective_to IS NOT NULL))",
            name="ck_room_model_publications_current_status",
        ),
        CheckConstraint(
            "(effective_to IS NULL OR effective_to >= effective_from)",
            name="ck_room_model_publications_effective_dates",
        ),
        Index("ix_room_model_publications_version_room", "model_version_id", "room_id"),
        Index("ix_room_model_publications_room_effective", "room_id", "effective_from"),
    )


class SnapshotRoomContextRecord(Base):
    """Persistent showtime-to-room resolution and historical 3D model version binding."""

    __tablename__ = "snapshot_room_contexts"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    source_snapshot_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("cgv_source_snapshots.id", ondelete="RESTRICT"),
        nullable=False,
    )
    cinema_id: Mapped[str] = mapped_column(String(64), nullable=False)
    session_id: Mapped[str] = mapped_column(String(64), nullable=False)
    show_date: Mapped[str] = mapped_column(String(32), nullable=False)
    cgv_room_label: Mapped[str | None] = mapped_column(
        String(128), nullable=True
    )
    resolved_room_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("cinema_rooms.id", ondelete="RESTRICT"),
        nullable=True,
    )
    resolved_model_version_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("room_model_versions.id", ondelete="RESTRICT"),
        nullable=True,
    )
    publication_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("room_model_publications.id", ondelete="RESTRICT"),
        nullable=True,
    )
    resolution_status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="UNRESOLVED"
    )
    metadata_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        nullable=False,
        default=dict,
        server_default=text("'{}'::jsonb"),
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        server_default=func.now(),
    )

    __table_args__ = (
        UniqueConstraint("source_snapshot_id", name="uq_snapshot_room_contexts_snapshot_id"),
        CheckConstraint(
            "resolution_status IN ('RESOLVED', 'UNRESOLVED', 'AMBIGUOUS', 'UNREGISTERED', 'CONFLICT')",
            name="ck_snapshot_room_contexts_status",
        ),
        CheckConstraint(
            "((resolution_status = 'RESOLVED' AND resolved_room_id IS NOT NULL AND cgv_room_label IS NOT NULL) OR "
            "(resolution_status != 'RESOLVED' AND resolved_room_id IS NULL AND resolved_model_version_id IS NULL AND publication_id IS NULL))",
            name="ck_snapshot_room_contexts_resolution_consistency",
        ),
        CheckConstraint(
            "(publication_id IS NULL OR (resolved_model_version_id IS NOT NULL AND resolved_room_id IS NOT NULL))",
            name="ck_snapshot_room_contexts_model_binding",
        ),
        Index("ix_snapshot_room_contexts_showtime", "cinema_id", "session_id", "show_date"),
        Index(
            "ix_snapshot_room_contexts_resolved_room",
            "resolved_room_id",
            postgresql_where=text("resolved_room_id IS NOT NULL"),
        ),
    )


class CGVRoomMappingRecord(Base):
    """Upstream CGV room label mapping pointing to a physical cinema room."""

    __tablename__ = "cgv_room_mappings"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    cinema_id: Mapped[str] = mapped_column(String(64), nullable=False)
    raw_cgv_room_label: Mapped[str] = mapped_column(String(128), nullable=False)
    normalized_cgv_room_label: Mapped[str] = mapped_column(String(128), nullable=False)
    room_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    mapping_type: Mapped[str] = mapped_column(
        String(32), nullable=False, default="EXACT_AUTO"
    )
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="ACTIVE"
    )
    confidence_score: Mapped[float] = mapped_column(
        Double, nullable=False, default=1.0
    )
    verified_by: Mapped[str | None] = mapped_column(String(128), nullable=True)
    verified_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        server_default=func.now(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        server_default=func.now(),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    # Relationships
    room: Mapped["CinemaRoomRecord"] = relationship(
        "CinemaRoomRecord",
        back_populates="mappings",
        foreign_keys="[CGVRoomMappingRecord.room_id, CGVRoomMappingRecord.cinema_id]",
    )

    __table_args__ = (
        ForeignKeyConstraint(
            ["room_id", "cinema_id"],
            ["cinema_rooms.id", "cinema_rooms.cinema_id"],
            name="fk_cgv_room_mappings_room_cinema",
            ondelete="RESTRICT",
        ),
        CheckConstraint(
            "mapping_type IN ('EXACT_AUTO', 'MANUAL_VERIFIED', 'ALIAS', 'SYSTEM_MIGRATED')",
            name="ck_cgv_room_mappings_type",
        ),
        CheckConstraint(
            "status IN ('ACTIVE', 'CONFLICT', 'DEPRECATED', 'SUSPENDED')",
            name="ck_cgv_room_mappings_status",
        ),
        CheckConstraint(
            "confidence_score >= 0.0 AND confidence_score <= 1.0",
            name="ck_cgv_room_mappings_confidence",
        ),
        Index(
            "uq_cgv_room_mappings_active_label",
            "cinema_id",
            "normalized_cgv_room_label",
            unique=True,
            postgresql_where=text("status = 'ACTIVE'"),
        ),
        Index("ix_cgv_room_mappings_room_id", "room_id"),
        Index("ix_cgv_room_mappings_cinema_status", "cinema_id", "status"),
    )

