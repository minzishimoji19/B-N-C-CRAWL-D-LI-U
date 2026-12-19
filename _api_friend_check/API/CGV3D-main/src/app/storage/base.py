"""Abstract storage provider interface, key validation, and typed metadata."""

from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from pathlib import Path
import re
from typing import NewType

from app.storage.exceptions import InvalidStorageKeyError, SecurityPathTraversalError

StagingKey = NewType("StagingKey", str)
PermanentKey = NewType("PermanentKey", str)

_STAGING_KEY_RE = re.compile(r"^tmp/uploads/[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+)*$")
_PERMANENT_KEY_RE = re.compile(
    r"^models/[A-Za-z0-9_-]{1,32}/[A-Za-z0-9_-]{1,32}/v[1-9][0-9]{0,5}/model\.glb$"
)
_SAFE_SEGMENT_RE = re.compile(r"^[A-Za-z0-9_-]{1,32}$")
_SAFE_UPLOAD_ID_RE = re.compile(r"^[A-Za-z0-9_-]{8,64}$")


class AssetScope(str, Enum):
    """Storage namespace scope for an asset key."""

    STAGED = "STAGED"
    PERMANENT = "PERMANENT"


@dataclass(frozen=True)
class StagedAssetMetadata:
    """Metadata describing a temporary in-flight staged asset."""

    staging_key: StagingKey
    file_size_bytes: int
    sha256_hash: str
    staged_at: datetime


@dataclass(frozen=True)
class StoredAssetMetadata:
    """Metadata describing an immutable stored permanent binary asset."""

    permanent_key: PermanentKey
    file_size_bytes: int
    content_type: str
    sha256_hash: str
    last_modified: datetime
    etag: str


@dataclass(frozen=True)
class AssetMetadata:
    """Unified metadata returned when inspecting either a staged or permanent asset."""

    key: str
    scope: AssetScope
    file_size_bytes: int
    content_type: str
    sha256_hash: str
    last_modified: datetime
    etag: str


@dataclass(frozen=True)
class QuarantineResult:
    """Outcome of an idempotent orphan asset quarantine operation."""

    permanent_key: PermanentKey
    quarantined: bool
    quarantine_path: Path | None
    already_absent: bool
    reason: str


def build_staging_key(upload_id: str) -> StagingKey:
    """Construct a validated server-generated staging key."""
    if not _SAFE_UPLOAD_ID_RE.match(upload_id):
        raise InvalidStorageKeyError(
            "upload_id must be 8-64 alphanumeric, underscore, or hyphen characters."
        )
    return StagingKey(f"tmp/uploads/{upload_id}.tmp")


def build_permanent_key(
    cinema_id: str, room_code: str, version_number: int
) -> PermanentKey:
    """Construct a validated server-generated immutable permanent asset key."""
    if not _SAFE_SEGMENT_RE.match(cinema_id):
        raise InvalidStorageKeyError(f"Invalid cinema_id for storage key: {cinema_id!r}")
    if not _SAFE_SEGMENT_RE.match(room_code):
        raise InvalidStorageKeyError(f"Invalid room_code for storage key: {room_code!r}")
    if version_number <= 0 or version_number > 999999:
        raise InvalidStorageKeyError(
            f"version_number must be between 1 and 999999, got {version_number}."
        )
    return PermanentKey(f"models/{cinema_id}/{room_code}/v{version_number}/model.glb")


def validate_storage_key(key: str) -> AssetScope:
    """Normalize-check and classify a storage key without performing filesystem I/O.

    Rejects backslashes, drive letters, leading slashes, null bytes, and traversal
    components before any path inspection occurs.
    """
    if not key or "\x00" in key:
        raise SecurityPathTraversalError("Storage key must be non-empty and free of null bytes.")
    if "\\" in key or ":" in key or key.startswith("/"):
        raise SecurityPathTraversalError(f"Unsafe storage key format: {key!r}")

    parts = key.split("/")
    if any(part in ("", ".", "..") for part in parts):
        raise SecurityPathTraversalError(f"Path traversal segment in storage key: {key!r}")

    if _STAGING_KEY_RE.match(key):
        return AssetScope.STAGED
    if _PERMANENT_KEY_RE.match(key):
        return AssetScope.PERMANENT

    raise InvalidStorageKeyError(f"Storage key does not match allowed namespaces: {key!r}")


class AssetStorageProvider(ABC):
    """Abstract asynchronous interface for 3D binary asset storage."""

    @abstractmethod
    async def stage_stream(
        self,
        staging_key: StagingKey,
        stream: AsyncIterator[bytes],
        *,
        max_size_bytes: int | None = None,
    ) -> StagedAssetMetadata:
        """Stream binary chunks into temporary staging storage using exclusive creation."""

    async def store_stream(
        self,
        staging_key: StagingKey,
        stream: AsyncIterator[bytes],
        *,
        max_size_bytes: int | None = None,
    ) -> StagedAssetMetadata:
        """Alias for stage_stream() preserving interface compatibility."""
        return await self.stage_stream(
            staging_key, stream, max_size_bytes=max_size_bytes
        )

    @abstractmethod
    async def open_stream(
        self,
        key: StagingKey | PermanentKey,
        *,
        byte_start: int | None = None,
        byte_end: int | None = None,
    ) -> AsyncIterator[bytes]:
        """Stream binary chunks from staged or permanent storage with byte-range support."""

    @abstractmethod
    async def get_metadata(self, key: StagingKey | PermanentKey) -> AssetMetadata:
        """Retrieve metadata (size, SHA-256, etag) for a staged or permanent asset."""

    @abstractmethod
    async def exists(self, key: StagingKey | PermanentKey) -> bool:
        """Check whether a staged or permanent asset exists."""

    @abstractmethod
    async def promote(
        self,
        staging_key: StagingKey,
        permanent_key: PermanentKey,
        *,
        content_type: str = "model/gltf-binary",
    ) -> StoredAssetMetadata:
        """Promote a staged asset to an immutable permanent key without overwriting."""

    @abstractmethod
    async def discard_staged(self, staging_key: StagingKey) -> bool:
        """Safely discard and clean up an unpromoted staging asset."""

    @abstractmethod
    async def quarantine_asset(
        self,
        permanent_key: PermanentKey,
        *,
        reason: str = "orphaned",
    ) -> QuarantineResult:
        """Idempotently move an unreferenced permanent asset to quarantine."""

    @abstractmethod
    async def resolve_url(
        self,
        permanent_key: PermanentKey,
        *,
        expires_in_seconds: int = 3600,
    ) -> str:
        """Resolve an access URL for a permanent asset."""

    @abstractmethod
    async def list_keys(
        self,
        scope: AssetScope,
    ) -> list[tuple[StagingKey | PermanentKey, datetime]]:
        """List validated keys and last-modified UTC timestamps within a storage scope."""
