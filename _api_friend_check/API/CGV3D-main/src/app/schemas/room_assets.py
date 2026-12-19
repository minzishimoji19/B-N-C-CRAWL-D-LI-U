"""Pydantic HTTP response schemas for Sprint 1B.2.5 Asset Upload & Inspection APIs."""

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from app.schemas.common import ResponseMeta


class ValidationIssueDTO(BaseModel):
    """Serialized GLB validation error or warning."""

    model_config = ConfigDict(frozen=True)

    code: str
    message: str
    tier: str
    offset: int | None = None
    field: str | None = None


class GLBValidationSummaryDTO(BaseModel):
    """Serialized two-tier GLB validation result."""

    model_config = ConfigDict(frozen=True)

    valid: bool
    validation_level: str
    detected_glb_version: int | None = None
    file_size_bytes: int
    json_chunk_size_bytes: int | None = None
    bin_chunk_size_bytes: int | None = None
    asset_version: str | None = None
    asset_min_version: str | None = None
    generator: str | None = None
    errors: list[ValidationIssueDTO] = []
    warnings: list[ValidationIssueDTO] = []


class AdminAssetUploadData(BaseModel):
    """Response payload for administrative GLB upload (never leaks filesystem paths)."""

    model_config = ConfigDict(frozen=True)

    version_id: UUID
    room_id: UUID
    room_model_id: UUID
    version_number: int
    status: str
    asset_format: str
    asset_file_size_bytes: int
    asset_sha256: str
    staging_cleaned: bool
    validation: GLBValidationSummaryDTO
    warnings: list[str] = []
    created_at: datetime


class AdminAssetUploadResponse(BaseModel):
    """Envelope for administrative GLB upload."""

    model_config = ConfigDict(frozen=True)

    data: AdminAssetUploadData
    meta: ResponseMeta


class PublicationSummaryDTO(BaseModel):
    """Current publication association for an inspected model version."""

    model_config = ConfigDict(frozen=True)

    publication_id: UUID
    is_current: bool
    effective_from: datetime
    effective_to: datetime | None = None


class AdminAssetInspectionData(BaseModel):
    """Response payload for administrative asset inspection (never leaks filesystem paths)."""

    model_config = ConfigDict(frozen=True)

    version_id: UUID
    room_id: UUID
    room_model_id: UUID
    version_number: int
    status: str
    exists_in_storage: bool
    integrity_matches: bool
    db_file_size_bytes: int
    db_sha256: str
    storage_file_size_bytes: int | None = None
    storage_sha256: str | None = None
    glb_validation_metadata: dict[str, Any] = {}
    current_publication: PublicationSummaryDTO | None = None
    created_at: datetime
    validated_at: datetime | None = None


class AdminAssetInspectionResponse(BaseModel):
    """Envelope for administrative asset inspection."""

    model_config = ConfigDict(frozen=True)

    data: AdminAssetInspectionData
    meta: ResponseMeta
