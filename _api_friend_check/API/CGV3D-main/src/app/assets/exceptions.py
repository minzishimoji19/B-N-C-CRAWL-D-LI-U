"""Domain exceptions for RoomAssetService and asset reconciliation."""

from uuid import UUID

from app.validation.schemas import GLBValidationResult


class RoomAssetError(Exception):
    """Base exception for all room asset orchestration errors."""


class AssetValidationFailedError(RoomAssetError):
    """Raised when a staged GLB fails Tier 1 or Tier 2 validation."""

    def __init__(self, validation_result: GLBValidationResult) -> None:
        self.validation_result = validation_result
        codes = ", ".join(e.code for e in validation_result.errors) or "UNKNOWN"
        super().__init__(f"GLB validation failed with error codes: {codes}")


class AssetPromotionError(RoomAssetError):
    """Raised when promoting a validated asset to permanent storage fails."""


class AssetCommitAmbiguousError(RoomAssetError):
    """Raised when DB commit outcome is uncertain after permanent promotion.

    The permanent asset is intentionally preserved on disk until reconciliation.
    """

    def __init__(
        self,
        message: str,
        *,
        permanent_key: str,
        room_id: UUID,
        version_number: int,
    ) -> None:
        self.permanent_key = permanent_key
        self.room_id = room_id
        self.version_number = version_number
        super().__init__(message)


class AssetReconciliationError(RoomAssetError):
    """Raised when an unrecoverable error occurs during reconciliation."""
