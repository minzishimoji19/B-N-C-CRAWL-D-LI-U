"""Immutable domain models for CGV source snapshots and derived pricing snapshots."""

from datetime import datetime, timezone
from enum import Enum
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, field_validator, model_validator

from app.integrations.cgv.normalized_models import (
    NormalizedSeatMap,
    SeatMapDiagnostics,
)
from app.services.pricing.models import (
    FrozenDict,
    PricingDiagnostics,
    PricingModel,
    PricingResult,
    PricingWarning,
)
from app.services.rooms.models import SnapshotRoomContext
from app.services.rooms.resolution import CGVRoomResolutionResult


class SnapshotSourceType(str, Enum):
    """Origin of a derived pricing snapshot."""

    CGV_FETCH = "CGV_FETCH"
    PRICING_REFRESH = "PRICING_REFRESH"


def _ensure_utc(value: datetime) -> datetime:
    """Ensure a datetime is timezone-aware UTC."""
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


class CGVSourceSnapshot(BaseModel):
    """Immutable normalized seat-map snapshot captured from upstream CGV."""

    model_config = ConfigDict(frozen=True)

    snapshot_id: UUID
    cinema_id: str
    session_id: str
    show_date: str
    retrieved_at: datetime
    created_at: datetime
    seatmap: NormalizedSeatMap
    diagnostics: SeatMapDiagnostics

    @field_validator("retrieved_at", "created_at")
    @classmethod
    def validate_utc(cls, value: datetime) -> datetime:
        return _ensure_utc(value)


class PricingSnapshot(BaseModel):
    """Immutable derived pricing snapshot linked to a CGV source snapshot and pricing version."""

    model_config = ConfigDict(frozen=True)

    pricing_snapshot_id: UUID
    source_snapshot_id: UUID
    pricing_version: int | None = None
    pricing_model: PricingModel
    currency: str
    source_type: SnapshotSourceType
    applied_deltas: FrozenDict
    pricing_calculated_at: datetime
    created_at: datetime
    pricing_result: PricingResult
    diagnostics: PricingDiagnostics

    @field_validator("pricing_version", mode="before")
    @classmethod
    def validate_pricing_version(cls, value: Any) -> int | None:
        if value is None:
            return None
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            raise ValueError(
                f"pricing_version must be a strict positive integer >= 1 (got {value!r})."
            )
        return value

    @field_validator("pricing_calculated_at", "created_at")
    @classmethod
    def validate_utc(cls, value: datetime) -> datetime:
        return _ensure_utc(value)


class SnapshotBundle(BaseModel):
    """Consistent paired view of a CGV source snapshot and its associated pricing snapshot."""

    model_config = ConfigDict(frozen=True)

    source_snapshot: CGVSourceSnapshot
    pricing_snapshot: PricingSnapshot
    room_context: SnapshotRoomContext | None = None
    room_resolution: CGVRoomResolutionResult | None = None

    @model_validator(mode="after")
    def verify_snapshot_binding(self) -> "SnapshotBundle":
        """Guarantee source data, pricing data, and room context belong to the exact same source snapshot."""
        if self.pricing_snapshot.source_snapshot_id != self.source_snapshot.snapshot_id:
            raise ValueError(
                "PricingSnapshot.source_snapshot_id does not match CGVSourceSnapshot.snapshot_id."
            )
        if (
            self.room_context is not None
            and self.room_context.source_snapshot_id != self.source_snapshot.snapshot_id
        ):
            raise ValueError(
                "SnapshotRoomContext.source_snapshot_id does not match CGVSourceSnapshot.snapshot_id."
            )
        return self

    @property
    def source_snapshot_id(self) -> UUID:
        return self.source_snapshot.snapshot_id

    @property
    def pricing_snapshot_id(self) -> UUID:
        return self.pricing_snapshot.pricing_snapshot_id

    @property
    def cinema_id(self) -> str:
        return self.source_snapshot.cinema_id

    @property
    def session_id(self) -> str:
        return self.source_snapshot.session_id

    @property
    def show_date(self) -> str:
        return self.source_snapshot.show_date

    @property
    def retrieved_at(self) -> datetime:
        return self.source_snapshot.retrieved_at

    @property
    def pricing_calculated_at(self) -> datetime:
        return self.pricing_snapshot.pricing_calculated_at

    @property
    def pricing_version(self) -> int | None:
        return self.pricing_snapshot.pricing_version

    @property
    def source_type(self) -> SnapshotSourceType:
        return self.pricing_snapshot.source_type

    @property
    def source_diagnostics(self) -> SeatMapDiagnostics:
        return self.source_snapshot.diagnostics

    @property
    def pricing_diagnostics(self) -> PricingDiagnostics:
        return self.pricing_snapshot.diagnostics

    @property
    def warnings(self) -> tuple[PricingWarning, ...]:
        return self.pricing_snapshot.pricing_result.warnings
