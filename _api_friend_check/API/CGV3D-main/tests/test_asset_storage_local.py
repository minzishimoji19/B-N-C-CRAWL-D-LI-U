"""Unit and async filesystem tests for Sprint 1B.2.2 AssetStorageProvider & LocalStorageProvider."""

import asyncio
from collections.abc import AsyncIterator
import hashlib
import json
import os
from pathlib import Path
import stat as stat_mod
import threading
from unittest.mock import patch

import pytest

from app.core.config import Settings
from app.storage import (
    AssetAlreadyExistsError,
    AssetNotFoundError,
    AssetScope,
    InvalidStorageKeyError,
    LocalStorageProvider,
    PermanentKey,
    SecurityPathTraversalError,
    StagingKey,
    StagingKeyCollisionError,
    StorageQuotaExceededError,
    build_permanent_key,
    build_staging_key,
    get_storage_provider,
)


async def _chunks_from_bytes(data: bytes, chunk_size: int = 1024) -> AsyncIterator[bytes]:
    """Yield byte slices of chunk_size from data."""
    if not data:
        return
    for offset in range(0, len(data), chunk_size):
        yield data[offset : offset + chunk_size]


@pytest.fixture
def storage_provider(tmp_path: Path) -> LocalStorageProvider:
    """Create an isolated LocalStorageProvider in a temporary directory."""
    return LocalStorageProvider(
        root_dir=tmp_path,
        max_asset_size_bytes=1024 * 1024,  # 1 MB for tests
        chunk_size_bytes=64 * 1024,  # 64 KB
    )


async def test_stage_stream_success_sha256_and_byte_count(
    storage_provider: LocalStorageProvider,
) -> None:
    """Staging a stream computes exact SHA-256 and byte count and persists file."""
    payload = b"glTF-binary-payload-" * 500
    expected_sha256 = hashlib.sha256(payload).hexdigest()
    staging_key = build_staging_key("upload_0001")

    meta = await storage_provider.stage_stream(staging_key, _chunks_from_bytes(payload, 777))

    assert meta.staging_key == staging_key
    assert meta.file_size_bytes == len(payload)
    assert meta.sha256_hash == expected_sha256
    assert await storage_provider.exists(staging_key) is True


async def test_store_stream_alias_works(
    storage_provider: LocalStorageProvider,
) -> None:
    """store_stream() delegates cleanly to stage_stream()."""
    payload = b"alias-test-data"
    staging_key = build_staging_key("upload_alias_1")
    meta = await storage_provider.store_stream(staging_key, _chunks_from_bytes(payload))
    assert meta.file_size_bytes == len(payload)
    assert await storage_provider.exists(staging_key) is True


async def test_stage_empty_stream(storage_provider: LocalStorageProvider) -> None:
    """Staging an empty stream succeeds with 0 bytes and empty SHA-256."""
    staging_key = build_staging_key("upload_empty_1")
    meta = await storage_provider.stage_stream(staging_key, _chunks_from_bytes(b""))

    assert meta.file_size_bytes == 0
    assert meta.sha256_hash == hashlib.sha256(b"").hexdigest()
    assert await storage_provider.exists(staging_key) is True


async def test_stage_max_size_enforcement_and_cleanup(
    storage_provider: LocalStorageProvider,
) -> None:
    """Exceeding max_size_bytes raises StorageQuotaExceededError and removes partial file."""
    staging_key = build_staging_key("upload_too_large")
    oversized = b"x" * 2048

    with pytest.raises(StorageQuotaExceededError):
        await storage_provider.stage_stream(
            staging_key,
            _chunks_from_bytes(oversized, chunk_size=512),
            max_size_bytes=1024,
        )

    assert await storage_provider.exists(staging_key) is False


async def test_large_upstream_chunk_bounded_provider_buffer(tmp_path: Path) -> None:
    """Large upstream chunks are sliced so provider writes never exceed chunk_size_bytes."""
    chunk_limit = 4096  # 4 KB
    provider = LocalStorageProvider(
        root_dir=tmp_path,
        max_asset_size_bytes=10 * 1024 * 1024,
        chunk_size_bytes=chunk_limit,
    )
    large_chunk = os.urandom(35_000)  # ~35 KB single chunk (> 8x chunk_limit)
    staging_key = build_staging_key("upload_large_chunk")

    write_sizes: list[int] = []
    real_fdopen = os.fdopen

    class _WriteSpy:
        def __init__(self, inner: object) -> None:
            self._inner = inner

        def write(self, data: bytes) -> int:
            write_sizes.append(len(data))
            return self._inner.write(data)  # type: ignore[attr-defined]

        def __getattr__(self, name: str) -> object:
            return getattr(self._inner, name)

    with patch("app.storage.local.os.fdopen", side_effect=lambda fd, mode: _WriteSpy(real_fdopen(fd, mode))):
        meta = await provider.stage_stream(staging_key, _chunks_from_bytes(large_chunk, chunk_size=len(large_chunk)))

    assert meta.file_size_bytes == len(large_chunk)
    assert meta.sha256_hash == hashlib.sha256(large_chunk).hexdigest()
    assert all(size <= chunk_limit for size in write_sizes)
    assert len(write_sizes) == (len(large_chunk) + chunk_limit - 1) // chunk_limit


async def test_staging_exclusive_creation_prevents_collision(
    storage_provider: LocalStorageProvider,
) -> None:
    """Staging to an already existing staging key raises StagingKeyCollisionError."""
    staging_key = build_staging_key("upload_dup_key")
    await storage_provider.stage_stream(staging_key, _chunks_from_bytes(b"first"))

    with pytest.raises(StagingKeyCollisionError):
        await storage_provider.stage_stream(staging_key, _chunks_from_bytes(b"second"))

    # Original staged content remains intact
    meta = await storage_provider.get_metadata(staging_key)
    assert meta.sha256_hash == hashlib.sha256(b"first").hexdigest()


async def test_promote_success_and_no_overwrite_collision(
    storage_provider: LocalStorageProvider,
) -> None:
    """Promoting stages asset atomically and rejects overwriting existing permanent key."""
    payload_v1 = b"version-1-glb-content"
    payload_v2 = b"version-2-attempted-overwrite"
    staging_1 = build_staging_key("upload_promo_1")
    staging_2 = build_staging_key("upload_promo_2")
    permanent_key = build_permanent_key("006", "CINEMA_01", 1)

    await storage_provider.stage_stream(staging_1, _chunks_from_bytes(payload_v1))
    stored_meta = await storage_provider.promote(staging_1, permanent_key)

    assert stored_meta.permanent_key == permanent_key
    assert stored_meta.file_size_bytes == len(payload_v1)
    assert stored_meta.sha256_hash == hashlib.sha256(payload_v1).hexdigest()
    assert await storage_provider.exists(permanent_key) is True

    # Attempt collision onto same permanent_key
    await storage_provider.stage_stream(staging_2, _chunks_from_bytes(payload_v2))
    with pytest.raises(AssetAlreadyExistsError):
        await storage_provider.promote(staging_2, permanent_key)

    # Original permanent asset must remain completely unmodified
    read_back = b"".join([c async for c in storage_provider.open_stream(permanent_key)])
    assert read_back == payload_v1


async def test_promote_missing_staging_raises_not_found(
    storage_provider: LocalStorageProvider,
) -> None:
    """Promoting a non-existent staging key raises AssetNotFoundError."""
    with pytest.raises(AssetNotFoundError):
        await storage_provider.promote(
            build_staging_key("missing_staging_1"),
            build_permanent_key("006", "CINEMA_01", 99),
        )


async def test_open_stream_full_and_byte_ranges_and_metadata(
    storage_provider: LocalStorageProvider,
) -> None:
    """open_stream supports full reads and byte-range slicing; get_metadata returns unified metadata."""
    payload = b"0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    staging_key = build_staging_key("upload_read_1")
    permanent_key = build_permanent_key("006", "IMAX_01", 1)

    await storage_provider.stage_stream(staging_key, _chunks_from_bytes(payload))
    await storage_provider.promote(staging_key, permanent_key)

    # Full read
    full_data = b"".join([c async for c in storage_provider.open_stream(permanent_key)])
    assert full_data == payload

    # Byte range read
    sliced = b"".join(
        [c async for c in storage_provider.open_stream(permanent_key, byte_start=10, byte_end=15)]
    )
    assert sliced == b"ABCDEF"

    # Metadata inspection
    perm_meta = await storage_provider.get_metadata(permanent_key)
    assert perm_meta.scope == AssetScope.PERMANENT
    assert perm_meta.file_size_bytes == len(payload)
    assert perm_meta.sha256_hash == hashlib.sha256(payload).hexdigest()
    assert perm_meta.content_type == "model/gltf-binary"


async def test_discard_staged_cleanup(storage_provider: LocalStorageProvider) -> None:
    """discard_staged removes staging file and is idempotent if already absent."""
    staging_key = build_staging_key("upload_discard_1")
    await storage_provider.stage_stream(staging_key, _chunks_from_bytes(b"temp"))

    assert await storage_provider.discard_staged(staging_key) is True
    assert await storage_provider.exists(staging_key) is False
    assert await storage_provider.discard_staged(staging_key) is False


async def test_quarantine_asset_and_idempotency(
    storage_provider: LocalStorageProvider,
) -> None:
    """quarantine_asset moves permanent asset with audit sidecar and is idempotent on retry."""
    payload = b"orphaned-glb-bytes"
    staging_key = build_staging_key("upload_orphan_1")
    permanent_key = build_permanent_key("006", "ROOM_02", 1)

    await storage_provider.stage_stream(staging_key, _chunks_from_bytes(payload))
    await storage_provider.promote(staging_key, permanent_key)

    first = await storage_provider.quarantine_asset(permanent_key, reason="test_orphan")
    assert first.quarantined is True
    assert first.already_absent is False
    assert first.quarantine_path is not None
    assert first.quarantine_path.exists()
    assert first.quarantine_path.read_bytes() == payload
    assert await storage_provider.exists(permanent_key) is False

    # Verify sidecar JSON audit file
    sidecar = first.quarantine_path.with_suffix(".json")
    assert sidecar.exists()
    audit = json.loads(sidecar.read_text(encoding="utf-8"))
    assert audit["original_permanent_key"] == permanent_key
    assert audit["sha256_hash"] == hashlib.sha256(payload).hexdigest()
    assert audit["reason"] == "test_orphan"

    # Second call is idempotent
    second = await storage_provider.quarantine_asset(permanent_key, reason="test_orphan")
    assert second.quarantined is False
    assert second.already_absent is True
    assert second.quarantine_path is None


@pytest.mark.parametrize(
    "bad_key",
    [
        "../../etc/passwd",
        "tmp/uploads/../secrets.txt",
        "models\\006\\ROOM_01\\v1\\model.glb",
        "/models/006/ROOM_01/v1/model.glb",
        "C:/models/006/ROOM_01/v1/model.glb",
        "tmp/uploads/bad\x00name.tmp",
    ],
)
async def test_path_traversal_attempts_rejected(
    storage_provider: LocalStorageProvider, bad_key: str
) -> None:
    """Unsafe or traversal storage keys are rejected before filesystem access."""
    with pytest.raises(SecurityPathTraversalError):
        await storage_provider.get_metadata(bad_key)  # type: ignore[arg-type]


async def test_invalid_namespace_key_rejected(
    storage_provider: LocalStorageProvider,
) -> None:
    """Keys outside allowed tmp/uploads or models namespaces raise InvalidStorageKeyError."""
    with pytest.raises(InvalidStorageKeyError):
        await storage_provider.get_metadata("other/namespace/file.glb")  # type: ignore[arg-type]


async def test_symlink_attack_rejected(
    storage_provider: LocalStorageProvider, tmp_path: Path
) -> None:
    """Symlink or junction detected in path component raises SecurityPathTraversalError."""
    staging_key = StagingKey("tmp/uploads/symlink_target.tmp")

    fake_stat = os.stat_result(
        (stat_mod.S_IFLNK | 0o777, 0, 0, 1, 0, 0, 0, 0, 0, 0)
    )
    with patch("app.storage.local.os.lstat", return_value=fake_stat):
        with pytest.raises(SecurityPathTraversalError):
            await storage_provider.get_metadata(staging_key)


async def test_interrupted_and_cancelled_upload_cleanup(
    storage_provider: LocalStorageProvider, tmp_path: Path
) -> None:
    """Interrupted or cancelled upload cleans up partial staging files without leaking."""
    staging_key = build_staging_key("upload_cancel_1")

    async def _failing_stream() -> AsyncIterator[bytes]:
        yield b"partial-data"
        raise asyncio.CancelledError()

    with pytest.raises(asyncio.CancelledError):
        await storage_provider.stage_stream(staging_key, _failing_stream())

    assert await storage_provider.exists(staging_key) is False
    uploads_dir = tmp_path / "tmp" / "uploads"
    if uploads_dir.exists():
        assert list(uploads_dir.iterdir()) == []


async def test_async_filesystem_offloaded_to_worker_thread(
    storage_provider: LocalStorageProvider,
) -> None:
    """Verify filesystem writes execute in a worker thread, not on the event loop thread."""
    loop_thread_id = threading.get_ident()
    worker_thread_ids: list[int] = []
    real_fsync = os.fsync

    def _spy_fsync(fd: int) -> None:
        worker_thread_ids.append(threading.get_ident())
        real_fsync(fd)

    with patch("app.storage.local.os.fsync", side_effect=_spy_fsync):
        await storage_provider.stage_stream(
            build_staging_key("upload_thread_check"),
            _chunks_from_bytes(b"thread-check-bytes"),
        )

    assert len(worker_thread_ids) == 1
    assert worker_thread_ids[0] != loop_thread_id


def test_factory_creates_local_provider(tmp_path: Path) -> None:
    """get_storage_provider constructs LocalStorageProvider from Settings."""
    settings = Settings(STORAGE_LOCAL_ROOT=str(tmp_path))
    provider = get_storage_provider(settings)
    assert isinstance(provider, LocalStorageProvider)
    assert provider.root_dir == tmp_path.resolve()
