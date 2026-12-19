"""Pydantic schemas for static cinema room layout configuration endpoints."""

from typing import Literal
from pydantic import BaseModel, Field

from app.schemas.common import ResponseMeta

StaticSeatCategory = Literal["STANDARD", "VIP", "SWEETBOX"]


class StaticRoomDimensionsSchema(BaseModel):
    """Physical auditorium dimensions in MODEL_LOCAL meters (+Y up, -Z forward)."""

    row_count: int = Field(..., gt=0)
    seats_per_row: int = Field(..., gt=0)
    seat_spacing: float = Field(..., gt=0)
    row_spacing: float = Field(..., gt=0)
    aisle_width: float = Field(..., ge=0)
    side_aisle_width: float = Field(..., ge=0)
    seat_width: float = Field(..., gt=0)
    seat_depth: float = Field(..., gt=0)
    seat_height: float = Field(..., gt=0)
    first_row_z: float
    first_row_elevation_y: float
    row_elevation_step_y: float


class StaticRowTierRuleSchema(BaseModel):
    """Defines which physical rows belong to each static seat category."""

    from_row_index: int = Field(..., ge=0)
    to_row_index: int = Field(..., ge=0)
    seat_type: StaticSeatCategory


class StaticRoomLayoutSchema(BaseModel):
    """Static cinema room layout descriptor (physical structure only, no live availability)."""

    layout_id: str
    layout_name: str
    description: str
    total_seats: int
    dimensions: StaticRoomDimensionsSchema
    row_tiers: list[StaticRowTierRuleSchema]
    is_static_layout: Literal[True] = True


class StaticRoomLayoutListData(BaseModel):
    """List wrapper for static room layouts."""

    items: list[StaticRoomLayoutSchema] = Field(default_factory=list)
    total: int


class StaticRoomLayoutListApiResponse(BaseModel):
    """Standard API envelope for GET /api/v1/room-layouts."""

    data: StaticRoomLayoutListData
    meta: ResponseMeta


class StaticRoomLayoutResolutionData(BaseModel):
    """Resolved static room layout for a selected cinema, room label, or screening format."""

    cinema_id: str | None = None
    requested_room_name: str | None = None
    requested_format_name: str | None = None
    matched_rule: str
    layout: StaticRoomLayoutSchema


class StaticRoomLayoutApiResponse(BaseModel):
    """Standard API envelope for single static room layout retrieval."""

    data: StaticRoomLayoutSchema
    meta: ResponseMeta


class StaticRoomLayoutResolutionApiResponse(BaseModel):
    """Standard API envelope for GET /api/v1/room-layouts/resolve."""

    data: StaticRoomLayoutResolutionData
    meta: ResponseMeta
