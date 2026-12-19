"""Versioned Pydantic response schemas for Sprint 1B.4 3D Viewer Read API."""

from datetime import datetime
from enum import Enum
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.integrations.cgv.normalized_models import (
    NormalizedSeatStatus,
    NormalizedSeatType,
    SeatIdentitySource,
)
from app.schemas.common import ResponseMeta
from app.schemas.seatmap_snapshots import SeatRowSchema
from app.services.pricing.models import PricingModel
from app.services.rooms.models import (
    AssetFormat,
    MappingConfidence,
    ModelVersionStatus,
    RoomResolutionStatus,
    ScreenType,
)

VIEWER_SCHEMA_VERSION: int = 1


class ViewerRenderMode(str, Enum):
    """Recommended client rendering mode derived from backend resolution and mapping state."""

    THREE_D = "3D"
    THREE_D_PARTIAL = "3D_PARTIAL"
    TWO_D_FALLBACK = "2D_FALLBACK"


class ViewerFallbackReason(str, Enum):
    """Explicit machine-readable reason when full 3D rendering is unavailable or partial."""

    NONE = "NONE"
    ROOM_UNRESOLVED = "ROOM_UNRESOLVED"
    ROOM_AMBIGUOUS = "ROOM_AMBIGUOUS"
    ROOM_CONFLICT = "ROOM_CONFLICT"
    MODEL_NOT_PUBLISHED = "MODEL_NOT_PUBLISHED"
    MODEL_NOT_FOUND = "MODEL_NOT_FOUND"
    MODEL_NOT_VALIDATED = "MODEL_NOT_VALIDATED"
    PUBLICATION_NOT_EFFECTIVE = "PUBLICATION_NOT_EFFECTIVE"
    ASSET_UNAVAILABLE = "ASSET_UNAVAILABLE"
    SEAT_MAPPING_INCOMPLETE = "SEAT_MAPPING_INCOMPLETE"


class SeatMappingCompleteness(str, Enum):
    """Aggregate 3D seat-to-anchor mapping coverage across all real seats in the snapshot."""

    COMPLETE = "COMPLETE"
    PARTIAL = "PARTIAL"
    EMPTY = "EMPTY"
    NOT_APPLICABLE = "NOT_APPLICABLE"


class ViewerSeatMappingStatus(str, Enum):
    """Per-seat 3D anchor resolution state."""

    MAPPED = "MAPPED"
    UNMAPPED = "UNMAPPED"
    INVALID_IDENTITY = "INVALID_IDENTITY"


class SeatmapSourceStatus(str, Enum):
    """High-level normalization health of the persisted CGV source seatmap."""

    OK = "OK"
    PARTIAL_WARNINGS = "PARTIAL_WARNINGS"


class Vec3Schema(BaseModel):
    """3D Cartesian position in model-local meters."""

    model_config = ConfigDict(frozen=True)

    x: float
    y: float
    z: float


class QuaternionSchema(BaseModel):
    """Normalized unit quaternion (xyzw) representing seat orientation in model-local space."""

    model_config = ConfigDict(frozen=True)

    x: float
    y: float
    z: float
    w: float


class ViewerSnapshotSchema(BaseModel):
    """Persisted CGV source and pricing snapshot metadata."""

    model_config = ConfigDict(frozen=True)

    snapshot_id: UUID
    pricing_snapshot_id: UUID
    cinema_id: str
    session_id: str
    show_date: str
    captured_at: datetime
    pricing_calculated_at: datetime
    pricing_version: int | None = None
    pricing_model: PricingModel
    currency: str
    seatmap_source_status: SeatmapSourceStatus


class ViewerRoomContextSchema(BaseModel):
    """Sanitized physical room resolution descriptor (never leaks admin notes or raw metadata)."""

    model_config = ConfigDict(frozen=True)

    resolution_status: RoomResolutionStatus
    resolved_room_id: UUID | None = None
    room_display_name: str | None = None
    room_label: str | None = None
    screen_type: ScreenType | None = None
    resolution_warning: str | None = None


class ViewerModelSchema(BaseModel):
    """Published historical 3D room model descriptor and short-lived capability URL."""

    model_config = ConfigDict(frozen=True)

    model_available: bool
    room_model_id: UUID | None = None
    model_version_id: UUID | None = None
    publication_id: UUID | None = None
    model_status: ModelVersionStatus | None = None
    model_version_number: int | None = None
    asset_url: str | None = None
    asset_token_expires_at: datetime | None = None
    asset_sha256: str | None = None
    asset_size_bytes: int | None = None
    asset_format: AssetFormat | None = None


class ViewerCoordinateSystemSchema(BaseModel):
    """Explicit canonical glTF 2.0 / Three.js coordinate system contract."""

    model_config = ConfigDict(frozen=True)

    handedness: str = "RIGHT_HANDED"
    up_axis: str = "+Y"
    forward_axis: str = "-Z"
    position_unit: str = "METERS"
    rotation_representation: str = "UNIT_QUATERNION_XYZW"
    coordinate_space: str = "MODEL_LOCAL"
    origin_convention: str = "SCREEN_BOTTOM_CENTER"
    stored_metadata: dict[str, Any] = Field(default_factory=dict)


class ViewerFallbackSchema(BaseModel):
    """Explicit 3D availability, fallback reason, and mapping coverage summary."""

    model_config = ConfigDict(frozen=True)

    render_mode: ViewerRenderMode
    fallback_reason: ViewerFallbackReason
    mapping_completeness: SeatMappingCompleteness
    total_real_seats: int
    mapped_seat_count: int
    unmapped_seat_count: int


class ViewerSeatSchema(BaseModel):
    """Single real CGV seat with pricing, availability, and validated 3D anchor transform."""

    model_config = ConfigDict(frozen=True)

    seat_identity: str | None
    identity_source: SeatIdentitySource | None = None
    cgv_seat_id: str | None = None
    area_code: str | None = None
    row_label: str
    seat_number: str
    column: int
    source_order: int
    seat_type: NormalizedSeatType | None = None
    availability_status: NormalizedSeatStatus
    is_priced: bool
    is_selectable: bool
    original_price: int | None = None
    applicable_delta: int | None = None
    selling_price: int | None = None
    currency: str
    couple_code: str | None = None
    color_hex: str | None = None
    mapping_status: ViewerSeatMappingStatus
    mapping_confidence: MappingConfidence | None = None
    anchor_id: UUID | None = None
    anchor_key: str | None = None
    position: Vec3Schema | None = None
    rotation: QuaternionSchema | None = None


class ViewerSweetBoxPairSchema(BaseModel):
    """Paired Sweet Box pricing and 3D anchor coverage descriptor."""

    model_config = ConfigDict(frozen=True)

    couple_code: str
    seat_ids: tuple[str, str]
    seat_identities: tuple[str, str] = Field(default_factory=tuple)
    original_pair_price: int
    pair_delta: int | None = None
    selling_pair_price: int | None = None
    currency: str
    mapped_seat_count: int
    all_seats_mapped: bool

    @model_validator(mode="before")
    @classmethod
    def populate_seat_identities(cls, data: Any) -> Any:
        if isinstance(data, dict):
            if "seat_identities" not in data or not data["seat_identities"]:
                data = dict(data)
                data["seat_identities"] = data.get("seat_ids", ())
        return data


class ViewerData(BaseModel):
    """Complete read-only 3D viewer and 2D fallback descriptor for a single persisted snapshot."""

    model_config = ConfigDict(frozen=True)

    schema_version: int = VIEWER_SCHEMA_VERSION
    snapshot: ViewerSnapshotSchema
    room_context: ViewerRoomContextSchema
    model: ViewerModelSchema
    coordinate_system: ViewerCoordinateSystemSchema
    fallback: ViewerFallbackSchema
    seats: list[ViewerSeatSchema]
    sweet_box_pairs: list[ViewerSweetBoxPairSchema]
    rows: list[SeatRowSchema]


class ViewerApiResponse(BaseModel):
    """Standard API v1 envelope for GET /api/v1/seatmap-snapshots/{snapshot_id}/viewer."""

    model_config = ConfigDict(frozen=True)

    data: ViewerData
    meta: ResponseMeta
