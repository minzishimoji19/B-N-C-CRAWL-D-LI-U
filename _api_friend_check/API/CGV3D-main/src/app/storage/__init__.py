"""3D binary asset storage subsystem."""

from app.storage.base import (
    AssetMetadata,
    AssetScope,
    AssetStorageProvider,
    PermanentKey,
    QuarantineResult,
    StagedAssetMetadata,
    StagingKey,
    StoredAssetMetadata,
    build_permanent_key,
    build_staging_key,
    validate_storage_key,
)
from app.storage.exceptions import (
    AssetAlreadyExistsError,
    AssetNotFoundError,
    AssetStorageError,
    InvalidStorageKeyError,
    SecurityPathTraversalError,
    StagingKeyCollisionError,
    StorageIOError,
    StorageQuotaExceededError,
)
from app.storage.factory import get_storage_provider
from app.storage.local import LocalStorageProvider

__all__ = [
    "AssetAlreadyExistsError",
    "AssetMetadata",
    "AssetNotFoundError",
    "AssetScope",
    "AssetStorageError",
    "AssetStorageProvider",
    "InvalidStorageKeyError",
    "LocalStorageProvider",
    "PermanentKey",
    "QuarantineResult",
    "SecurityPathTraversalError",
    "StagedAssetMetadata",
    "StagingKey",
    "StagingKeyCollisionError",
    "StorageIOError",
    "StorageQuotaExceededError",
    "StoredAssetMetadata",
    "build_permanent_key",
    "build_staging_key",
    "get_storage_provider",
    "validate_storage_key",
]
