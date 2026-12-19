"""Immutable domain models and enums for Room Registry, 3D Models, Publications, and Resolution."""

from datetime import datetime, timezone
from enum import Enum
from types import MappingProxyType
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, GetCoreSchemaHandler, field_validator
from pydantic_core import core_schema


class FrozenJsonDict(dict[str, Any]):
    """Read-only JSON dictionary wrapper for immutable domain models."""

    @classmethod
    def __get_pydantic_core_schema__(
        cls, source_type: Any, handler: GetCoreSchemaHandler
    ) -> core_schema.CoreSchema:
        dict_schema = handler.generate_schema(dict[str, Any])
        return core_schema.chain_schema([
            dict_schema,
            core_schema.no_info_plain_validator_function(cls),
        ])

    def __setitem__(self, key: str, value: Any) -> None:
        raise TypeError("FrozenJsonDict is immutable; item assignment is forbidden.")

    def __delitem__(self, key: str) -> None:
        raise TypeError("FrozenJsonDict is immutable; item deletion is forbidden.")

    def pop(self, *args: Any, **kwargs: Any) -> Any:
        raise TypeError("FrozenJsonDict is immutable; pop() is forbidden.")

    def update(self, *args: Any, **kwargs: Any) -> None:
        raise TypeError("FrozenJsonDict is immutable; update() is forbidden.")

    def clear(self) -> None:
        raise TypeError("FrozenJsonDict is immutable; clear() is forbidden.")

    def setdefault(self, *args: Any, **kwargs: Any) -> Any:
        raise TypeError("FrozenJsonDict is immutable; setdefault() is forbidden.")


def _ensure_utc(value: datetime) -> datetime:
    """Ensure a datetime is timezone-aware UTC."""
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


class ScreenType(str, Enum):
    """Supported physical auditorium screen types."""

    STANDARD = "STANDARD"
    IMAX = "IMAX"
    FOUR_DX = "4DX"
    GOLD_CLASS = "GOLD_CLASS"
    STARIUM = "STARIUM"
    LAMOUR = "LAMOUR"
    PREMIUM = "PREMIUM"


class ModelVersionStatus(str, Enum):
    """Lifecycle states for a RoomModelVersion."""

    DRAFT = "DRAFT"
    VALIDATED = "VALIDATED"
    REJECTED = "REJECTED"
    DEPRECATED = "DEPRECATED"


class AssetFormat(str, Enum):
    """Supported 3D asset formats (MVP supports GLB only)."""

    GLB = "GLB"


class SeatTypeHint(str, Enum):
    """Spatial anchor seat category hint."""

    STANDARD = "STANDARD"
    VIP = "VIP"
    SWEET_BOX = "SWEET_BOX"
    UNKNOWN = "UNKNOWN"


class MappingConfidence(str, Enum):
    """Confidence level of a CGV-to-3D anchor mapping."""

    VERIFIED = "VERIFIED"
    MANUAL = "MANUAL"
    CANDIDATE = "CANDIDATE"


class RoomMappingType(str, Enum):
    """Origin and classification of a CGV room label mapping."""

    EXACT_AUTO = "EXACT_AUTO"
    MANUAL_VERIFIED = "MANUAL_VERIFIED"
    ALIAS = "ALIAS"
    SYSTEM_MIGRATED = "SYSTEM_MIGRATED"


class RoomMappingStatus(str, Enum):
    """Operational status of a CGV room label mapping."""

    ACTIVE = "ACTIVE"
    CONFLICT = "CONFLICT"
    DEPRECATED = "DEPRECATED"
    SUSPENDED = "SUSPENDED"


class RoomResolutionStatus(str, Enum):
    """Outcome of resolving a showtime's room label against registered cinema rooms."""

    RESOLVED = "RESOLVED"
    UNRESOLVED = "UNRESOLVED"
    AMBIGUOUS = "AMBIGUOUS"
    UNREGISTERED = "UNREGISTERED"
    CONFLICT = "CONFLICT"


class CinemaRoom(BaseModel):
    """Domain representation of a physical screening room within a cinema."""

    model_config = ConfigDict(frozen=True)

    id: UUID
    cinema_id: str
    room_code: str
    display_name: str
    cgv_room_label: str
    screen_type: ScreenType
    total_physical_seats: int | None = None
    is_active: bool = True
    metadata: FrozenJsonDict = Field(default_factory=lambda: FrozenJsonDict({}))
    created_at: datetime
    updated_at: datetime

    @field_validator("created_at", "updated_at")
    @classmethod
    def validate_utc(cls, value: datetime) -> datetime:
        return _ensure_utc(value)


class RoomModel(BaseModel):
    """Domain representation of a logical 3D digital twin for a physical room."""

    model_config = ConfigDict(frozen=True)

    id: UUID
    room_id: UUID
    name: str
    description: str | None = None
    created_at: datetime
    updated_at: datetime

    @field_validator("created_at", "updated_at")
    @classmethod
    def validate_utc(cls, value: datetime) -> datetime:
        return _ensure_utc(value)


class RoomModelVersion(BaseModel):
    """Domain representation of an immutable version of a room's 3D asset."""

    model_config = ConfigDict(frozen=True)

    id: UUID
    room_model_id: UUID
    room_id: UUID
    version_number: int
    status: ModelVersionStatus
    asset_uri: str
    asset_format: AssetFormat
    asset_file_size_bytes: int
    asset_sha256: str
    coordinate_system: FrozenJsonDict
    geometry_metadata: FrozenJsonDict = Field(default_factory=lambda: FrozenJsonDict({}))
    created_at: datetime
    validated_at: datetime | None = None

    @field_validator("created_at", "validated_at")
    @classmethod
    def validate_utc(cls, value: datetime | None) -> datetime | None:
        return _ensure_utc(value) if value is not None else None


class RoomSeatAnchor(BaseModel):
    """Domain representation of a physical 3D seat transformation anchor."""

    model_config = ConfigDict(frozen=True)

    id: UUID
    model_version_id: UUID
    anchor_key: str
    row_label: str
    seat_label: str
    position_x: float
    position_y: float
    position_z: float
    rotation_quaternion_x: float = 0.0
    rotation_quaternion_y: float = 0.0
    rotation_quaternion_z: float = 0.0
    rotation_quaternion_w: float = 1.0
    seat_type_hint: SeatTypeHint = SeatTypeHint.STANDARD
    is_active: bool = True
    metadata: FrozenJsonDict | None = None
    created_at: datetime

    @field_validator("created_at")
    @classmethod
    def validate_utc(cls, value: datetime) -> datetime:
        return _ensure_utc(value)


class RoomSeatMapping(BaseModel):
    """Domain representation of a CGV areacode-to-3D anchor binding."""

    model_config = ConfigDict(frozen=True)

    id: UUID
    model_version_id: UUID
    anchor_id: UUID
    cgv_areacode: str
    cgv_row_label: str
    cgv_seat_number: str
    couple_code: str | None = None
    mapping_confidence: MappingConfidence = MappingConfidence.VERIFIED
    created_at: datetime

    @field_validator("created_at")
    @classmethod
    def validate_utc(cls, value: datetime) -> datetime:
        return _ensure_utc(value)


class RoomModelPublication(BaseModel):
    """Domain representation of a room model version publication record."""

    model_config = ConfigDict(frozen=True)

    id: UUID
    room_id: UUID
    model_version_id: UUID
    is_current: bool
    published_by: str
    publication_reason: str
    validation_summary: FrozenJsonDict
    effective_from: datetime
    effective_to: datetime | None = None
    created_at: datetime

    @field_validator("effective_from", "effective_to", "created_at")
    @classmethod
    def validate_utc(cls, value: datetime | None) -> datetime | None:
        return _ensure_utc(value) if value is not None else None


class SnapshotRoomContext(BaseModel):
    """Domain representation of persisted showtime-to-room resolution for a source snapshot."""

    model_config = ConfigDict(frozen=True)

    id: UUID
    source_snapshot_id: UUID
    cinema_id: str
    session_id: str
    show_date: str
    cgv_room_label: str | None = None
    resolved_room_id: UUID | None = None
    resolved_model_version_id: UUID | None = None
    publication_id: UUID | None = None
    resolution_status: RoomResolutionStatus
    metadata: FrozenJsonDict = Field(default_factory=lambda: FrozenJsonDict({}))
    created_at: datetime

    @field_validator("created_at")
    @classmethod
    def validate_utc(cls, value: datetime) -> datetime:
        return _ensure_utc(value)


class RoomResolutionResult(BaseModel):
    """Aggregated resolution payload containing room context, active model version, anchors, and mappings."""

    model_config = ConfigDict(frozen=True)

    context: SnapshotRoomContext
    room: CinemaRoom | None = None
    model_version: RoomModelVersion | None = None
    publication: RoomModelPublication | None = None
    anchors: tuple[RoomSeatAnchor, ...] = Field(default_factory=tuple)
    mappings: tuple[RoomSeatMapping, ...] = Field(default_factory=tuple)

    @property
    def has_3d_model(self) -> bool:
        """True only when the room is resolved AND bound to a historical model version."""
        return (
            self.context.resolution_status == RoomResolutionStatus.RESOLVED
            and self.model_version is not None
        )


class CGVRoomMapping(BaseModel):
    """Domain representation of a CGV upstream room label mapped to a physical room."""

    model_config = ConfigDict(frozen=True)

    id: UUID
    cinema_id: str
    raw_cgv_room_label: str
    normalized_cgv_room_label: str
    room_id: UUID
    mapping_type: RoomMappingType
    status: RoomMappingStatus
    confidence_score: float = 1.0
    verified_by: str | None = None
    verified_at: datetime | None = None
    notes: str | None = None
    metadata: FrozenJsonDict = Field(default_factory=lambda: FrozenJsonDict({}))
    created_at: datetime
    updated_at: datetime

    @field_validator("verified_at", "created_at", "updated_at")
    @classmethod
    def validate_utc(cls, value: datetime | None) -> datetime | None:
        return _ensure_utc(value) if value is not None else None

