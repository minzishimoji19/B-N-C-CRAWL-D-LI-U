"""Local filesystem implementation of AssetStorageProvider."""

from collections.abc import AsyncIterator
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import stat as stat_mod
import uuid

import anyio

from app.storage.base import (
    AssetMetadata,
    AssetScope,
    AssetStorageProvider,
    PermanentKey,
    QuarantineResult,
    StagedAssetMetadata,
    StagingKey,
    StoredAssetMetadata,
    validate_storage_key,
)
from app.storage.exceptions import (
    AssetAlreadyExistsError,
    AssetNotFoundError,
    InvalidStorageKeyError,
    SecurityPathTraversalError,
    StagingKeyCollisionError,
    StorageIOError,
    StorageQuotaExceededError,
)

_BINARY_FLAG: int = getattr(os, "O_BINARY", 0)
_NOFOLLOW_FLAG: int = getattr(os, "O_NOFOLLOW", 0)


def _is_link_or_junction(path: Path, st: os.stat_result) -> bool:
    """Return True if path is a symlink or Windows NTFS junction."""
    if stat_mod.S_ISLNK(st.st_mode):
        return True
    is_junction = getattr(os.path, "isjunction", None)
    if is_junction is not None and is_junction(path):
        return True
    return False


class LocalStorageProvider(AssetStorageProvider):
    """Non-blocking local filesystem storage provider for 3D GLB assets."""

    def __init__(
        self,
        root_dir: Path | str,
        *,
        max_asset_size_bytes: int = 50 * 1024 * 1024,
        chunk_size_bytes: int = 64 * 1024,
        quarantine_subdir: str = "quarantine",
    ) -> None:
        if max_asset_size_bytes <= 0:
            raise ValueError("max_asset_size_bytes must be > 0.")
        if chunk_size_bytes <= 0:
            raise ValueError("chunk_size_bytes must be > 0.")
        # Resolve root_dir once at startup outside active request handling
        self.root_dir: Path = Path(root_dir).resolve()
        self._max_asset_size_bytes = max_asset_size_bytes
        self._chunk_size_bytes = chunk_size_bytes
        self._quarantine_subdir = quarantine_subdir.strip("/") or "quarantine"

    async def _resolve_safe_path(
        self,
        key: str,
        *,
        expected_scope: AssetScope | None = None,
    ) -> tuple[Path, AssetScope]:
        """Validate key format and inspect path components without following symlinks."""
        scope = validate_storage_key(key)
        if expected_scope is not None and scope != expected_scope:
            raise InvalidStorageKeyError(
                f"Expected {expected_scope.value} key, got {scope.value}: {key!r}"
            )

        parts = key.split("/")

        def _inspect_sync() -> Path:
            current = self.root_dir
            for part in parts:
                current = current / part
                try:
                    st = os.lstat(current)
                except FileNotFoundError:
                    continue
                if _is_link_or_junction(current, st):
                    raise SecurityPathTraversalError(
                        f"Symlink or junction detected in path component: {current}"
                    )

            resolved = current.resolve()
            if not resolved.is_relative_to(self.root_dir):
                raise SecurityPathTraversalError(
                    f"Resolved path escapes storage root: {key!r}"
                )
            return current

        target_path = await anyio.to_thread.run_sync(_inspect_sync)
        return target_path, scope

    async def stage_stream(
        self,
        staging_key: StagingKey,
        stream: AsyncIterator[bytes],
        *,
        max_size_bytes: int | None = None,
    ) -> StagedAssetMetadata:
        target_path, _ = await self._resolve_safe_path(
            staging_key, expected_scope=AssetScope.STAGED
        )
        size_limit = (
            max_size_bytes if max_size_bytes is not None else self._max_asset_size_bytes
        )
        if size_limit <= 0:
            raise ValueError("max_size_bytes must be > 0.")

        def _prepare_and_open() -> object:
            os.makedirs(target_path.parent, exist_ok=True)
            flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY | _BINARY_FLAG
            try:
                fd = os.open(target_path, flags, 0o600)
            except FileExistsError as exc:
                raise StagingKeyCollisionError(
                    f"Staging key already exists: {staging_key}"
                ) from exc
            except OSError as exc:
                raise StorageIOError(f"Failed to create staging file: {exc}") from exc
            return os.fdopen(fd, "wb")

        file_obj = await anyio.to_thread.run_sync(_prepare_and_open)
        hasher = hashlib.sha256()
        total_bytes = 0
        buffer = bytearray()

        async def _flush_buffer() -> None:
            if buffer:
                payload = bytes(buffer)
                buffer.clear()
                await anyio.to_thread.run_sync(file_obj.write, payload)  # type: ignore[attr-defined]

        try:
            async for chunk in stream:
                chunk_len = len(chunk)
                if chunk_len == 0:
                    continue
                if (total_bytes + chunk_len) > size_limit:
                    raise StorageQuotaExceededError(
                        f"Upload exceeds maximum allowed size of {size_limit} bytes."
                    )
                hasher.update(chunk)
                total_bytes += chunk_len

                offset = 0
                while offset < chunk_len:
                    space_left = self._chunk_size_bytes - len(buffer)
                    slice_end = min(offset + space_left, chunk_len)
                    buffer.extend(chunk[offset:slice_end])
                    offset = slice_end
                    if len(buffer) >= self._chunk_size_bytes:
                        await _flush_buffer()

            await _flush_buffer()

            def _sync_finish() -> None:
                file_obj.flush()  # type: ignore[attr-defined]
                os.fsync(file_obj.fileno())  # type: ignore[attr-defined]
                file_obj.close()  # type: ignore[attr-defined]

            await anyio.to_thread.run_sync(_sync_finish)
        except BaseException:
            with anyio.CancelScope(shield=True):
                def _cleanup_failed() -> None:
                    try:
                        file_obj.close()  # type: ignore[attr-defined]
                    except OSError:
                        pass
                    try:
                        target_path.unlink(missing_ok=True)
                    except OSError:
                        pass

                await anyio.to_thread.run_sync(_cleanup_failed)
            raise

        return StagedAssetMetadata(
            staging_key=staging_key,
            file_size_bytes=total_bytes,
            sha256_hash=hasher.hexdigest().lower(),
            staged_at=datetime.now(timezone.utc),
        )

    async def open_stream(
        self,
        key: StagingKey | PermanentKey,
        *,
        byte_start: int | None = None,
        byte_end: int | None = None,
    ) -> AsyncIterator[bytes]:
        if byte_start is not None and byte_start < 0:
            raise ValueError("byte_start must be >= 0.")
        if byte_end is not None and byte_start is not None and byte_end < byte_start:
            raise ValueError("byte_end must be >= byte_start.")

        target_path, _ = await self._resolve_safe_path(key)

        def _open_for_read() -> tuple[object, int]:
            flags = os.O_RDONLY | _BINARY_FLAG | _NOFOLLOW_FLAG
            try:
                fd = os.open(target_path, flags)
            except FileNotFoundError as exc:
                raise AssetNotFoundError(f"Asset not found: {key}") from exc
            except OSError as exc:
                raise StorageIOError(f"Failed to open asset {key}: {exc}") from exc

            try:
                st = os.fstat(fd)
                if not stat_mod.S_ISREG(st.st_mode):
                    raise StorageIOError(f"Asset path is not a regular file: {key}")
                file_obj = os.fdopen(fd, "rb")
            except BaseException:
                os.close(fd)
                raise
            return file_obj, st.st_size

        file_obj, file_size = await anyio.to_thread.run_sync(_open_for_read)

        try:
            start = byte_start or 0
            if start >= file_size:
                return
            end = min(byte_end, file_size - 1) if byte_end is not None else file_size - 1
            bytes_remaining = max(0, end - start + 1)

            if start > 0:
                await anyio.to_thread.run_sync(file_obj.seek, start)  # type: ignore[attr-defined]

            while bytes_remaining > 0:
                read_size = min(self._chunk_size_bytes, bytes_remaining)
                chunk = await anyio.to_thread.run_sync(file_obj.read, read_size)  # type: ignore[attr-defined]
                if not chunk:
                    break
                bytes_remaining -= len(chunk)
                yield chunk
        finally:
            with anyio.CancelScope(shield=True):
                await anyio.to_thread.run_sync(file_obj.close)  # type: ignore[attr-defined]

    async def get_metadata(self, key: StagingKey | PermanentKey) -> AssetMetadata:
        target_path, scope = await self._resolve_safe_path(key)
        chunk_size = self._chunk_size_bytes

        def _inspect_file() -> AssetMetadata:
            flags = os.O_RDONLY | _BINARY_FLAG | _NOFOLLOW_FLAG
            try:
                fd = os.open(target_path, flags)
            except FileNotFoundError as exc:
                raise AssetNotFoundError(f"Asset not found: {key}") from exc
            except OSError as exc:
                raise StorageIOError(f"Failed to inspect asset {key}: {exc}") from exc

            try:
                st = os.fstat(fd)
                if not stat_mod.S_ISREG(st.st_mode):
                    raise StorageIOError(f"Asset path is not a regular file: {key}")
                hasher = hashlib.sha256()
                with os.fdopen(fd, "rb") as f_obj:
                    while True:
                        chunk = f_obj.read(chunk_size)
                        if not chunk:
                            break
                        hasher.update(chunk)
                digest = hasher.hexdigest().lower()
                mtime = datetime.fromtimestamp(st.st_mtime, tz=timezone.utc)
                content_type = (
                    "model/gltf-binary"
                    if scope == AssetScope.PERMANENT
                    else "application/octet-stream"
                )
                return AssetMetadata(
                    key=key,
                    scope=scope,
                    file_size_bytes=st.st_size,
                    content_type=content_type,
                    sha256_hash=digest,
                    last_modified=mtime,
                    etag=digest,
                )
            except BaseException:
                # os.fdopen takes ownership once called; if fstat fails before fdopen, close fd
                raise

        return await anyio.to_thread.run_sync(_inspect_file)

    async def exists(self, key: StagingKey | PermanentKey) -> bool:
        try:
            target_path, _ = await self._resolve_safe_path(key)
        except (InvalidStorageKeyError, SecurityPathTraversalError):
            return False

        def _exists_sync() -> bool:
            try:
                st = os.lstat(target_path)
            except FileNotFoundError:
                return False
            if _is_link_or_junction(target_path, st):
                return False
            return stat_mod.S_ISREG(st.st_mode)

        return await anyio.to_thread.run_sync(_exists_sync)

    async def promote(
        self,
        staging_key: StagingKey,
        permanent_key: PermanentKey,
        *,
        content_type: str = "model/gltf-binary",
    ) -> StoredAssetMetadata:
        staging_src, _ = await self._resolve_safe_path(
            staging_key, expected_scope=AssetScope.STAGED
        )
        permanent_dst, _ = await self._resolve_safe_path(
            permanent_key, expected_scope=AssetScope.PERMANENT
        )
        chunk_size = self._chunk_size_bytes

        def _promote_sync() -> StoredAssetMetadata:
            try:
                src_stat = os.lstat(staging_src)
            except FileNotFoundError as exc:
                raise AssetNotFoundError(
                    f"Staged asset not found: {staging_key}"
                ) from exc
            if _is_link_or_junction(staging_src, src_stat) or not stat_mod.S_ISREG(
                src_stat.st_mode
            ):
                raise StorageIOError(f"Invalid staged asset file: {staging_key}")

            try:
                os.lstat(permanent_dst)
                raise AssetAlreadyExistsError(
                    f"Permanent asset already exists and cannot be overwritten: {permanent_key}"
                )
            except FileNotFoundError:
                pass

            dest_dir = permanent_dst.parent
            os.makedirs(dest_dir, exist_ok=True)
            promo_tmp = dest_dir / f".promote_{uuid.uuid4().hex}.tmp"

            flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY | _BINARY_FLAG
            try:
                tmp_fd = os.open(promo_tmp, flags, 0o600)
            except FileExistsError as exc:
                raise StorageIOError(
                    f"Temporary promotion file collision: {promo_tmp}"
                ) from exc

            hasher = hashlib.sha256()
            total_bytes = 0
            try:
                with (
                    open(staging_src, "rb") as f_src,
                    os.fdopen(tmp_fd, "wb") as f_tmp,
                ):
                    while True:
                        chunk = f_src.read(chunk_size)
                        if not chunk:
                            break
                        hasher.update(chunk)
                        total_bytes += len(chunk)
                        f_tmp.write(chunk)
                    f_tmp.flush()
                    os.fsync(f_tmp.fileno())

                if os.name == "posix":
                    try:
                        os.link(promo_tmp, permanent_dst)
                    except FileExistsError as exc:
                        raise AssetAlreadyExistsError(
                            f"Permanent asset already exists: {permanent_key}"
                        ) from exc
                    except OSError as exc:
                        raise StorageIOError(
                            f"POSIX hardlink promotion failed: {exc}"
                        ) from exc
                    finally:
                        promo_tmp.unlink(missing_ok=True)

                    try:
                        dir_fd = os.open(dest_dir, os.O_RDONLY)
                        try:
                            os.fsync(dir_fd)
                        finally:
                            os.close(dir_fd)
                    except OSError:
                        pass
                else:
                    try:
                        os.rename(promo_tmp, permanent_dst)
                    except FileExistsError as exc:
                        raise AssetAlreadyExistsError(
                            f"Permanent asset already exists: {permanent_key}"
                        ) from exc
                    except OSError as exc:
                        raise StorageIOError(
                            f"Windows atomic rename failed: {exc}"
                        ) from exc
            finally:
                if promo_tmp.exists():
                    promo_tmp.unlink(missing_ok=True)

            dst_stat = os.lstat(permanent_dst)
            digest = hasher.hexdigest().lower()
            mtime = datetime.fromtimestamp(dst_stat.st_mtime, tz=timezone.utc)
            return StoredAssetMetadata(
                permanent_key=permanent_key,
                file_size_bytes=total_bytes,
                content_type=content_type,
                sha256_hash=digest,
                last_modified=mtime,
                etag=digest,
            )

        return await anyio.to_thread.run_sync(_promote_sync)

    async def discard_staged(self, staging_key: StagingKey) -> bool:
        target_path, _ = await self._resolve_safe_path(
            staging_key, expected_scope=AssetScope.STAGED
        )

        def _discard_sync() -> bool:
            try:
                target_path.unlink()
                return True
            except FileNotFoundError:
                return False
            except OSError as exc:
                raise StorageIOError(
                    f"Failed to discard staged asset {staging_key}: {exc}"
                ) from exc

        return await anyio.to_thread.run_sync(_discard_sync)

    async def quarantine_asset(
        self,
        permanent_key: PermanentKey,
        *,
        reason: str = "orphaned",
    ) -> QuarantineResult:
        permanent_src, _ = await self._resolve_safe_path(
            permanent_key, expected_scope=AssetScope.PERMANENT
        )
        chunk_size = self._chunk_size_bytes

        def _quarantine_sync() -> QuarantineResult:
            try:
                src_stat = os.lstat(permanent_src)
            except FileNotFoundError:
                return QuarantineResult(
                    permanent_key=permanent_key,
                    quarantined=False,
                    quarantine_path=None,
                    already_absent=True,
                    reason=reason,
                )

            if _is_link_or_junction(permanent_src, src_stat) or not stat_mod.S_ISREG(
                src_stat.st_mode
            ):
                raise SecurityPathTraversalError(
                    f"Refusing to quarantine non-regular file or symlink: {permanent_key}"
                )

            hasher = hashlib.sha256()
            with open(permanent_src, "rb") as f_src:
                while True:
                    chunk = f_src.read(chunk_size)
                    if not chunk:
                        break
                    hasher.update(chunk)
            digest = hasher.hexdigest().lower()

            date_dir = datetime.now(timezone.utc).strftime("%Y%m%d")
            quarantine_dir = self.root_dir / self._quarantine_subdir / date_dir
            os.makedirs(quarantine_dir, exist_ok=True)

            sanitized_name = permanent_key.replace("/", "_")
            unique_suffix = uuid.uuid4().hex[:12]
            quarantine_file = quarantine_dir / f"{sanitized_name}.{unique_suffix}.glb"
            sidecar_file = quarantine_dir / f"{sanitized_name}.{unique_suffix}.json"

            shutil.move(str(permanent_src), str(quarantine_file))

            audit_payload = {
                "original_permanent_key": permanent_key,
                "quarantined_at": datetime.now(timezone.utc).isoformat(),
                "reason": reason,
                "sha256_hash": digest,
                "file_size_bytes": src_stat.st_size,
            }
            sidecar_tmp = quarantine_dir / f".{unique_suffix}.json.tmp"
            with open(sidecar_tmp, "w", encoding="utf-8") as f_meta:
                json.dump(audit_payload, f_meta, indent=2)
                f_meta.flush()
                os.fsync(f_meta.fileno())
            os.replace(sidecar_tmp, sidecar_file)

            return QuarantineResult(
                permanent_key=permanent_key,
                quarantined=True,
                quarantine_path=quarantine_file,
                already_absent=False,
                reason=reason,
            )

        return await anyio.to_thread.run_sync(_quarantine_sync)

    async def resolve_url(
        self,
        permanent_key: PermanentKey,
        *,
        expires_in_seconds: int = 3600,
    ) -> str:
        validate_storage_key(permanent_key)
        return f"/api/v1/rooms/assets/{permanent_key.removeprefix('models/')}"

    async def list_keys(
        self,
        scope: AssetScope,
    ) -> list[tuple[StagingKey | PermanentKey, datetime]]:
        """List all valid staged or permanent keys with their UTC mtime off the event loop."""
        base_subdir = "tmp/uploads" if scope == AssetScope.STAGED else "models"

        def _scan_sync() -> list[tuple[StagingKey | PermanentKey, datetime]]:
            scan_root = self.root_dir / base_subdir
            if not scan_root.exists():
                return []
            results: list[tuple[StagingKey | PermanentKey, datetime]] = []
            for dirpath, _dirnames, filenames in os.walk(scan_root, followlinks=False):
                for fname in filenames:
                    if fname.startswith("."):
                        continue
                    full_path = Path(dirpath) / fname
                    try:
                        st = os.lstat(full_path)
                    except FileNotFoundError:
                        continue
                    if _is_link_or_junction(full_path, st) or not stat_mod.S_ISREG(st.st_mode):
                        continue
                    rel_key = full_path.relative_to(self.root_dir).as_posix()
                    try:
                        detected_scope = validate_storage_key(rel_key)
                    except (InvalidStorageKeyError, SecurityPathTraversalError):
                        continue
                    if detected_scope != scope:
                        continue
                    mtime = datetime.fromtimestamp(st.st_mtime, tz=timezone.utc)
                    typed_key: StagingKey | PermanentKey = (
                        StagingKey(rel_key)
                        if scope == AssetScope.STAGED
                        else PermanentKey(rel_key)
                    )
                    results.append((typed_key, mtime))
            results.sort(key=lambda item: item[0])
            return results

        return await anyio.to_thread.run_sync(_scan_sync)
