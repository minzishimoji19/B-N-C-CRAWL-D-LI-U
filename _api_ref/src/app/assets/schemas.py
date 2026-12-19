"""Typed request, result, and reconciliation schemas for RoomAssetService."""

from datetime import datetime
from enum import Enum
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from app.services.rooms.models import RoomModelVersion
from app.validation.schemas import GLBValidationResult


class AssetUploadResult(BaseModel):
    """Result of staging, validating, promoting, and persisting a room model asset."""

    model_config = ConfigDict(frozen=True)

    version: RoomModelVersion
    validation: GLBValidationResult
    permanent_key: str
    staging_cleaned: bool
    warnings: tuple[str, ...] = ()


class AssetMetadataInspection(BaseModel):
    """Comparison of persisted database asset metadata against physical storage."""

    model_config = ConfigDict(frozen=True)

    version_id: UUID
    room_id: UUID
    permanent_key: str
    exists_in_storage: bool
    db_file_size_bytes: int
    db_sha256: str
    storage_file_size_bytes: int | None = None
    storage_sha256: str | None = None
    integrity_matches: bool


class ReconciliationAction(str, Enum):
    """Observable action taken by the asset reconciler."""

    DISCARDED_EXPIRED_STAGING = "DISCARDED_EXPIRED_STAGING"
    PRESERVED_ACTIVE_STAGING = "PRESERVED_ACTIVE_STAGING"
    QUARANTINED_ORPHAN_PERMANENT = "QUARANTINED_ORPHAN_PERMANENT"
    PRESERVED_REFERENCED_PERMANENT = "PRESERVED_REFERENCED_PERMANENT"
    PRESERVED_WITHIN_GRACE_PERIOD = "PRESERVED_WITHIN_GRACE_PERIOD"
    DETECTED_MISSING_PERMANENT_ASSET = "DETECTED_MISSING_PERMANENT_ASSET"
    DETECTED_HASH_OR_SIZE_MISMATCH = "DETECTED_HASH_OR_SIZE_MISMATCH"
    SKIPPED_DB_UNAVAILABLE = "SKIPPED_DB_UNAVAILABLE"


class ReconciliationItem(BaseModel):
    """Single audited item produced during a reconciliation pass."""

    model_config = ConfigDict(frozen=True)

    key: str
    action: ReconciliationAction
    detail: str


class ReconciliationReport(BaseModel):
    """Structured summary of an idempotent asset reconciliation run."""

    model_config = ConfigDict(frozen=True)

    started_at: datetime
    completed_at: datetime
    staging_scanned: int
    permanent_scanned: int
    db_versions_checked: int
    items: tuple[ReconciliationItem, ...] = ()
