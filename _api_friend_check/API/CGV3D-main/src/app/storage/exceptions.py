"""Domain exceptions for the 3D asset storage subsystem."""


class AssetStorageError(Exception):
    """Base exception for all asset storage errors."""


class InvalidStorageKeyError(AssetStorageError):
    """Raised when a storage key violates format or namespace rules."""


class SecurityPathTraversalError(AssetStorageError):
    """Raised when a path escapes the storage root or traverses a symlink."""


class AssetNotFoundError(AssetStorageError):
    """Raised when a requested staged or permanent asset does not exist."""


class AssetAlreadyExistsError(AssetStorageError):
    """Raised when attempting to overwrite an immutable permanent asset."""


class StagingKeyCollisionError(AssetStorageError):
    """Raised when a staging key already exists (exclusive creation failure)."""


class StorageQuotaExceededError(AssetStorageError):
    """Raised when an incoming asset stream exceeds the configured size limit."""


class StorageIOError(AssetStorageError):
    """Raised when an underlying filesystem or storage I/O operation fails."""
