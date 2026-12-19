"""Pydantic HTTP request/response schemas for Sprint 1B.3.4 Admin Room Mapping APIs."""

from datetime import datetime
from enum import Enum
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.common import ResponseMeta
from app.services.rooms.models import (
    CGVRoomMapping,
    RoomMappingStatus,
    RoomMappingType,
)


class ConflictResolutionAction(str, Enum):
    """Explicit administrative decision for resolving a CONFLICT room mapping."""

    SELECT_ROOM = "SELECT_ROOM"
    DEPRECATE = "DEPRECATE"
    SUSPEND = "SUSPEND"


class RoomMappingDTO(BaseModel):
    """Serialized administrative representation of a CGV room label mapping."""

    model_config = ConfigDict(frozen=True)

    id: UUID
    cinema_id: str
    room_id: UUID
    raw_cgv_room_label: str
    normalized_cgv_room_label: str
    mapping_type: RoomMappingType
    status: RoomMappingStatus
    confidence_score: float
    verified_by: str | None = None
    verified_at: datetime | None = None
    notes: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime
    updated_at: datetime

    @classmethod
    def from_domain(cls, mapping: CGVRoomMapping) -> "RoomMappingDTO":
        return cls(
            id=mapping.id,
            cinema_id=mapping.cinema_id,
            room_id=mapping.room_id,
            raw_cgv_room_label=mapping.raw_cgv_room_label,
            normalized_cgv_room_label=mapping.normalized_cgv_room_label,
            mapping_type=mapping.mapping_type,
            status=mapping.status,
            confidence_score=mapping.confidence_score,
            verified_by=mapping.verified_by,
            verified_at=mapping.verified_at,
            notes=mapping.notes,
            metadata=dict(mapping.metadata),
            created_at=mapping.created_at,
            updated_at=mapping.updated_at,
        )


class CreateRoomMappingRequest(BaseModel):
    """Request payload for POST /api/v1/admin/cinemas/{cinema_id}/room-mappings."""

    model_config = ConfigDict(extra="forbid")

    room_id: UUID
    raw_cgv_room_label: str = Field(..., min_length=1, max_length=128)
    verify: bool = Field(
        default=False,
        description=(
            "Explicit verification flag. When True, verified_by is required and the "
            "mapping is created as MANUAL_VERIFIED. When False, creates an unverified ALIAS."
        ),
    )
    verified_by: str | None = Field(default=None, max_length=128)
    notes: str | None = Field(default=None, max_length=1000)


class VerifyRoomMappingRequest(BaseModel):
    """Request payload for POST /api/v1/admin/room-mappings/{mapping_id}/verify."""

    model_config = ConfigDict(extra="forbid")

    verified_by: str = Field(..., min_length=1, max_length=128)
    notes: str | None = Field(default=None, max_length=1000)


class ResolveRoomMappingConflictRequest(BaseModel):
    """Request payload for POST /api/v1/admin/room-mappings/{mapping_id}/resolve-conflict."""

    model_config = ConfigDict(extra="forbid")

    action: ConflictResolutionAction
    resolved_by: str = Field(..., min_length=1, max_length=128)
    target_room_id: UUID | None = Field(
        default=None,
        description="Required when action is SELECT_ROOM. Must belong to the same cinema.",
    )
    notes: str | None = Field(default=None, max_length=1000)


class UpdateRoomMappingStatusRequest(BaseModel):
    """Request payload for POST /api/v1/admin/room-mappings/{mapping_id}/status."""

    model_config = ConfigDict(extra="forbid")

    status: RoomMappingStatus
    changed_by: str = Field(..., min_length=1, max_length=128)
    notes: str | None = Field(default=None, max_length=1000)


class AdminRoomMappingResponse(BaseModel):
    """Envelope for single administrative room mapping responses."""

    model_config = ConfigDict(frozen=True)

    data: RoomMappingDTO
    meta: ResponseMeta


class AdminRoomMappingListResponse(BaseModel):
    """Envelope for listing administrative room mappings in a cinema."""

    model_config = ConfigDict(frozen=True)

    data: list[RoomMappingDTO]
    meta: ResponseMeta
