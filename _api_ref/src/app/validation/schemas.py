"""Typed validation result and diagnostic schemas for GLB assets."""

from enum import Enum

from pydantic import BaseModel, ConfigDict


class ValidationLevel(str, Enum):
    """Validation tiers supported by the GLB validator."""

    TIER_1_CONTAINER = "TIER_1_CONTAINER"
    TIER_2_STRUCTURAL = "TIER_2_STRUCTURAL"


class ValidationIssue(BaseModel):
    """Structured validation error or warning with stable diagnostic code."""

    model_config = ConfigDict(frozen=True)

    code: str
    message: str
    tier: ValidationLevel
    offset: int | None = None
    field: str | None = None


class GLBValidationResult(BaseModel):
    """Strongly typed outcome of two-tier GLB container and glTF JSON validation."""

    model_config = ConfigDict(frozen=True)

    valid: bool
    validation_level: ValidationLevel
    detected_glb_version: int | None = None
    file_size_bytes: int
    json_chunk_size_bytes: int | None = None
    bin_chunk_size_bytes: int | None = None
    asset_version: str | None = None
    asset_min_version: str | None = None
    generator: str | None = None
    errors: tuple[ValidationIssue, ...] = ()
    warnings: tuple[ValidationIssue, ...] = ()
