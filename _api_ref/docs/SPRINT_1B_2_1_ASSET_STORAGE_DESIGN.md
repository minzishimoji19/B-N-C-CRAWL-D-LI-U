# SPRINT 1B.2.1 — ASSET STORAGE ARCHITECTURE & IMPLEMENTATION DESIGN

| Document Metadata | Details |
| :--- | :--- |
| **Document ID** | CGV-3D-SPRINT-1B-2-1-DESIGN |
| **Title** | Asset Storage Architecture & Room Model Version Management Design |
| **Sprint** | Sprint 1B.2.1 |
| **Version** | **v1.5 — Final Targeted Architecture Correction** |
| **Status** | PENDING FINAL ARCHITECTURE REVIEW |
| **Target System** | CGV 3D Booking Assistance Platform (`cgv-mcp`) |
| **Author** | Senior Python Backend Architect |
| **Date** | 2026-11-23 |
| **Alembic Revision Base** | `0003_create_room_registry_tables` (Head — No DB Schema Changes in Sprint 1B.2.1) |

---

## Document Revision History

| Version | Date | Author | Summary of Changes |
| :--- | :--- | :--- | :--- |
| **v1.0** | 2026-11-23 | Backend Architect | Initial architectural design for Sprint 1B.2 asset storage and model version management. |
| **v1.1** | 2026-11-23 | Backend Architect | Added staging/promotion interface, crash-window analysis, reconciler draft, AnyIO thread offloading, and multi-tier validation. |
| **v1.2** | 2026-11-23 | Backend Architect | Separated model lifecycle from publication state; crash-safe same-volume promotion; glTF 2.0 chunk alignment; two-pass validation; snapshot authorization query. |
| **v1.3** | 2026-11-23 | Backend Architect | Distinguished confirmed rollback from ambiguous commit outcome; introduced durable ingestion manifest; component symlink traversal; bounded memory coalescing buffer. |
| **v1.4** | 2026-11-23 | Backend Architect | Manifest persistence & leasing; initial parent-room row lock synchronization; 64 KB chunk slicing; exclusive key creation; strict chunk subsets. |
| **v1.5** | 2026-11-23 | Backend Architect | **Final Targeted Architecture Corrections:**<br>1. **Authoritative Concurrency & Manifest Protocol (Sec 9.4):** Distinguished atomic file replacement from concurrent update serialization. Selected PostgreSQL parent-room row locking (`cinema_rooms.id`) as the authoritative coordinator for room versioning and reconciliation, retaining filesystem manifests for durable operational state. Acknowledged lack of filesystem compare-and-swap (CAS).<br>2. **Canonical Parent-Room Row-Lock Invariant (Sec 9.4.3, ADR 6):** Standardized on canonical `cinema_rooms.id`. Uploader holds lock across promotion and DB commit/rollback; reconciler must acquire exact same lock before inspecting version rows or quarantining. Fail-closed preservation when DB is down.<br>3. **Historical Asset Authorization & Capability Tokens (Sec 10.3):** Required non-null `context.publication_id`, `resolution_status == 'RESOLVED'`, exact room/version binding, exclusive `effective_to` temporal validation, and specified full HMAC-SHA256 capability-token contract with constant-time verification.<br>4. **Accurate Memory Complexity Accounting (Sec 6.2):** Separated upstream chunk memory from provider coalescing buffer; truthfully documented total per-upload memory bounds conditioned on upstream ASGI chunk sizes.<br>5. **Filesystem Path Security Reconciliation (Sec 6.4):** Aligned prose and code on `os.lstat` component traversal without following symlinks; documented TOCTOU windows, POSIX `O_NOFOLLOW` leaf protection, Windows reparse points, and local root boundaries.<br>6. **Permanent Asset Immutability Separation (Sec 5):** Removed generic `delete()` from `AssetStorageProvider`. Separated `discard_staged()`, `quarantine_asset()`, and restricted administrative garbage collection.<br>7. **Cloud Storage Nuances (Sec 7):** Refined S3 compatibility claims; documented conditional-write header requirements (`If-None-Match: "*"`) and non-universality across object stores.<br>8. **Test Plan & Evidence Calibration (Sec 14, 17):** Added 16 failure/concurrency test specifications; clearly separated proposed test specifications from passing baseline tests; calibrated review checklist. |

---

## 1. Executive Summary & Project Context

### 1.1 Project Mission & Boundaries
The **CGV 3D Booking Assistance Platform** is an independent, value-add booking-assistance service providing cinema patrons with an interactive, web-based 3D digital twin of cinema screening rooms. By rendering physical auditoriums in 3D, patrons can visually evaluate line-of-sight to the screen, seat elevation, acoustic positioning, and spatial distance prior to selecting their seats.

> [!IMPORTANT]
> **Strict Operational Boundaries:**
> - This platform is **NOT** an official CGV website, nor does it conduct automated purchasing, ticketing, seat reservations, cart-holds, or payment processing on CGV's systems.
> - All CGV upstream integration is strictly read-only, ephemeral, and bounded by cached snapshots (Sprint 1A).
> - Patrons select seats within the 3D twin, which redirects or assists them in executing their final booking directly through official CGV channels.

### 1.2 Digital Twin Architecture
The 3D visualization follows a **Hybrid Digital Twin** paradigm:
1. **Static Room Geometry:** Authored as standardized binary glTF (`.glb`) assets containing auditorium structural elements (floors, steps, walls, screen geometry, ceiling, exit doors, seat shells, and camera viewing frustums).
2. **Spatial Seat Anchors:** Named spatial transform nodes (`TransformNode` / `Mesh` origins) inside the GLB model, representing physical seat coordinates.
3. **Dynamic Operational Overlay:** Real-time seat status (AVAILABLE, BOOKED, RESERVED), category tiering (Standard, VIP, Sweetbox), and pricing snapshots fetched from CGV and projected dynamically onto the static 3D anchors at runtime.
4. **Independent Assets per Screening Room:** Each physical room (`cinema_rooms`) is linked to a logical 3D model (`room_models`) possessing versioned binary assets (`room_model_versions`).

### 1.3 Purpose of Sprint 1B.2.1
Sprint 1B.1 established the relational schema, repositories, services, and integration tests for the Room Registry and version lifecycle. However, physical GLB files cannot and must not be stored inside PostgreSQL. 

Sprint 1B.2 establishes the **binary asset storage subsystem**. Sprint 1B.2.1 provides the comprehensive, production-grade architectural specification governing:
- Provider-independent binary storage abstraction (`AssetStorageProvider`) with explicit staging and promotion stages.
- Non-blocking asynchronous local filesystem storage (`LocalStorageProvider`) for development, staging, and edge deployments.
- S3-compatible object storage (`S3StorageProvider`) for cloud production (AWS S3, Cloudflare R2, MinIO, Google Cloud Storage).
- Rigorous two-pass binary GLB validation pipeline (container integrity, glTF 2.0 structure parsing, 4-byte chunk alignment, and size budgeting).
- Storage and relational transaction synchronization with crash-safe promotion, durable manifest coordination, parent-room row locking (`cinema_rooms.id`), and race-free reconciliation.
- Strict separation between model lifecycle statuses (`DRAFT`, `VALIDATED`, `REJECTED`, `DEPRECATED`) and independent room publications (`room_model_publications`).

---

## 2. Technical Audit of Existing System

### 2.1 Codebase & Environment Audit
A comprehensive audit of the `cgv-mcp` repository was conducted:
- **Runtime:** Python 3.13.18, Windows 64-bit (`uv` managed).
- **Database Engine:** PostgreSQL 19.0 running on `localhost:5432/cgv3d`.
- **Frameworks:** FastAPI, SQLAlchemy 2.0 (asyncio + asyncpg), Alembic, Pydantic v2.
- **Current Alembic Revision:** `0003_create_room_registry_tables` (Head).
- **Existing Baseline Test Suite:** 110 passed, 2 skipped across unit, repository, and snapshot integration tests from Sprint 1A and 1B.1.

### 2.2 Relational Schema Inspection (`room_model_versions`)
The existing PostgreSQL table `room_model_versions`, created in migration `0003_create_room_registry_tables`, has the following exact schema:

```sql
CREATE TABLE room_model_versions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    room_model_id UUID NOT NULL REFERENCES room_models(id) ON DELETE RESTRICT,
    room_id UUID NOT NULL REFERENCES cinema_rooms(id) ON DELETE RESTRICT,
    version_number INTEGER NOT NULL,
    status VARCHAR(16) NOT NULL DEFAULT 'DRAFT',
    asset_uri VARCHAR(512) NOT NULL,
    asset_format VARCHAR(16) NOT NULL DEFAULT 'GLB',
    asset_file_size_bytes BIGINT NOT NULL,
    asset_sha256 VARCHAR(64) NOT NULL,
    coordinate_system JSONB NOT NULL DEFAULT '{"up": "+Y", "forward": "-Z", "unit": "meter"}'::jsonb,
    geometry_metadata_json JSONB NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    validated_at TIMESTAMPTZ NULL,
    deprecated_at TIMESTAMPTZ NULL,
    CONSTRAINT uq_room_model_versions_model_version UNIQUE (room_model_id, version_number),
    CONSTRAINT ck_room_model_versions_version_positive CHECK (version_number > 0),
    CONSTRAINT ck_room_model_versions_status CHECK (status IN ('DRAFT', 'VALIDATED', 'REJECTED', 'DEPRECATED')),
    CONSTRAINT ck_room_model_versions_format CHECK (asset_format = 'GLB'),
    CONSTRAINT ck_room_model_versions_file_size CHECK (asset_file_size_bytes > 0),
    CONSTRAINT ck_room_model_versions_sha256 CHECK (asset_sha256 ~ '^[0-9a-f]{64}$'),
    CONSTRAINT ck_room_model_versions_status_validated_at CHECK (
        (status IN ('VALIDATED', 'DEPRECATED') AND validated_at IS NOT NULL) OR
        (status IN ('DRAFT', 'REJECTED') AND validated_at IS NULL)
    )
);
```

### 2.3 Verification of Schema Sufficiency & Model Lifecycle
> [!IMPORTANT]
> **Key Database Invariants:**
> 1. `room_model_versions.status` supports **ONLY**: `DRAFT`, `VALIDATED`, `REJECTED`, and `DEPRECATED`.
> 2. `PUBLISHED` is **NOT** a status in `room_model_versions`. Publication is an independent operational event tracked in `room_model_publications` where `is_current = True`.
> 3. The schema already includes all necessary metadata columns (`asset_uri`, `asset_format`, `asset_file_size_bytes`, `asset_sha256`, `coordinate_system`, and `geometry_metadata_json`). **Sprint 1B.2 requires zero changes to the PostgreSQL schema or Alembic migration chain for its baseline single-node/shared-filesystem target.**

### 2.4 Existing Service Layer Audit
In `src/app/services/room_service.py` and `src/app/services/publication_service.py`:
- `RoomService.create_model_version()` is already implemented with parent room row locking (`SELECT ... FOR UPDATE` on `cinema_rooms`), strictly serializing concurrent version incrementing.
- Model version statuses (`DRAFT`, `VALIDATED`, `REJECTED`, `DEPRECATED`) and transitions are strictly enforced.
- Publication management is handled by `PublicationService.publish_model_version()`, which atomically deactivates previous publications (`is_current = False`, `effective_to = now()`) and inserts a new current publication (`is_current = True`).

---

## 3. Gap Analysis for Asset Storage

| Capability | Current State (Sprint 1B.1) | Required State (Sprint 1B.2) | Gap to Address |
| :--- | :--- | :--- | :--- |
| **Binary File Persistence** | None. `asset_uri` is accepted as a raw string without storage backend. | Abstracted async storage provider supporting staging, crash-safe promotion, and retrieval. | Build `src/app/storage/` module with factory and concrete implementations. |
| **Staging & Promotion Interface** | None. | Explicit two-phase staging (`stage_stream`) and crash-safe promotion (`promote`) with collision protection. | Define full `AssetStorageProvider` contract. |
| **Binary GLB Validation** | Application validates SHA-256 regex and file size > 0 only. | Multi-tier container and structural validation (magic bytes, version 2, alignment, JSON limits). | Implement `GLBValidator` in `src/app/services/rooms/asset_validator.py`. |
| **Non-blocking Disk I/O** | N/A (no disk I/O in service). | All filesystem I/O offloaded to worker threads via `anyio.to_thread.run_sync` with bounded chunk slicing. | Implement async-safe disk I/O in `LocalStorageProvider`. |
| **Crash Recovery & Reconciliation** | Basic DB rollback only. | Durable manifest coordination synchronized with parent-room database row locking (`cinema_rooms.id`). | Design `AssetStorageReconciler` and locking protocol. |
| **Delivery Authorization** | None. | Strict enforcement: `VALIDATED` + published (`is_current = True`), or `DEPRECATED` via snapshot & capability token verification. | Implement access control guards in routes. |

---

## 4. Architectural Principles

1. **Strict Decoupling of Binary Data from RDBMS:**
   PostgreSQL stores only relational entity integrity, metadata, validation timestamps, and immutable content hashes. Binary payloads (which can reach 10 MB – 50 MB per 3D room) are stored exclusively in dedicated blob/filesystem storage.
2. **Key Segregation (Staged vs Permanent):**
   In-flight uploads are held under ephemeral staging keys. Staging keys are isolated from the permanent key space and can be safely discarded without affecting versioned assets.
3. **Crash-Safe, Write-Once Permanent Immutability:**
   Permanent asset keys are strictly immutable. Once an asset is promoted to a permanent key, the storage layer guarantees it can never be silently overwritten or modified in place. Promotion never streams directly into permanent keys; it stages on the same volume and promotes atomically.
4. **Asynchronous Non-Blocking Execution with Event Loop Protection:**
   FastAPI's asyncio event loop must never be blocked by disk I/O. All synchronous filesystem calls (`open`, `close`, `read`, `write`, `fsync`, `rename`, `stat`, `lstat`, `makedirs`, `unlink`) are offloaded to worker threads using AnyIO.
5. **Two-Pass Validation Architecture:**
   To guarantee both event-loop responsiveness and deep binary verification, asset processing utilizes a clear two-pass workflow: Pass 1 streams, slices into bounded buffers, hashes, and stages chunks; Pass 2 validates the staged file.
6. **Authoritative Relational Lock Coordination:**
   Filesystem manifests provide durable operational metadata, but **PostgreSQL row-level locking on `cinema_rooms.id` serves as the authoritative coordinator** synchronizing uploads, version allocation, and reconciliation quarantine.

---

## 5. Storage Provider Abstraction (`AssetStorageProvider`)

### 5.1 Key Typing & Metadata Models
To prevent accidental misuse of staging paths as permanent keys and vice-versa, keys and metadata are strongly distinguished:

```python
"""src/app/storage/base.py - Storage Provider Interface."""

from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import NewType

# Type aliases for domain clarity
StagingKey = NewType("StagingKey", str)        # e.g., "tmp/uploads/b4a1...29d.tmp"
PermanentKey = NewType("PermanentKey", str)    # e.g., "models/006/CINEMA_01/v1/model.glb"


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
```

### 5.2 Abstract Base Interface Specification
All storage interactions occur through an asynchronous abstract base class. Permanent assets are immutable; generic `delete()` is intentionally omitted to prevent accidental removal of referenced assets:

```python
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
        """Stream binary chunks into temporary staging storage using exclusive creation.
        
        Args:
            staging_key: Unique ephemeral identifier in the staging namespace.
            stream: Asynchronous iterator yielding raw byte chunks.
            max_size_bytes: Maximum allowed byte count. If exceeded, writing halts
                            and StorageQuotaExceededError is raised.
                            
        Returns:
            StagedAssetMetadata containing total written bytes and sha256.
            
        Raises:
            StagingKeyCollisionError: If staging_key already exists.
            StorageQuotaExceededError: If the stream exceeds max_size_bytes.
            StorageIOError: If writing to the temporary storage fails.
        """
        ...

    @abstractmethod
    async def promote(
        self,
        staging_key: StagingKey,
        permanent_key: PermanentKey,
        *,
        content_type: str = "model/gltf-binary",
    ) -> StoredAssetMetadata:
        """Promote an asset from temporary staging to its permanent immutable location.
        
        CRITICAL INVARIANTS:
        1. Must verify that permanent_key does NOT already exist. If an asset already
           exists at permanent_key, promote MUST raise AssetAlreadyExistsError and
           MUST NOT overwrite or mutate the destination.
        2. Must be crash-safe: bytes must never be streamed directly into permanent_key.
           A temporary file on the same filesystem is prepared exclusively, flushed,
           and promoted atomically.
           
        Args:
            staging_key: Identifier of the valid staged asset.
            permanent_key: Target permanent storage key.
            content_type: MIME type of the asset.
            
        Returns:
            StoredAssetMetadata describing the permanent asset.
            
        Raises:
            AssetAlreadyExistsError: If permanent_key is already occupied.
            AssetNotFoundError: If staging_key does not exist.
            StorageIOError: If promotion fails.
        """
        ...

    @abstractmethod
    async def discard_staged(self, staging_key: StagingKey) -> bool:
        """Safely discard and clean up an unpromoted staging asset.
        
        Returns:
            True if removed, False if it did not exist.
        """
        ...

    @abstractmethod
    async def open_stream(
        self,
        permanent_key: PermanentKey,
        *,
        byte_start: int | None = None,
        byte_end: int | None = None,
    ) -> AsyncIterator[bytes]:
        """Stream binary chunks from permanent storage, supporting byte range requests.
        
        Args:
            permanent_key: Target permanent storage identifier.
            byte_start: Starting byte offset (inclusive), or None.
            byte_end: Ending byte offset (inclusive), or None.
            
        Returns:
            Asynchronous iterator yielding byte chunks.
            
        Raises:
            AssetNotFoundError: If the permanent key does not exist.
            StorageIOError: If reading fails.
        """
        ...

    @abstractmethod
    async def get_metadata(self, permanent_key: PermanentKey) -> StoredAssetMetadata:
        """Retrieve metadata for a permanent asset without reading its body."""
        ...

    @abstractmethod
    async def exists(self, permanent_key: PermanentKey) -> bool:
        """Check whether a permanent asset exists."""
        ...

    @abstractmethod
    async def quarantine_asset(
        self,
        permanent_key: PermanentKey,
        quarantine_dir: Path,
    ) -> Path:
        """Atomically move an unreferenced permanent asset to a safe quarantine location.
        
        IMMUTABILITY INVARIANT:
        This operation is restricted exclusively to the AssetStorageReconciler after
        verifying that no database references exist under the parent-room row lock.
        Normal application routes must never invoke this operation.
        
        Returns:
            The Path within quarantine_dir where the asset was moved.
            
        Raises:
            AssetNotFoundError: If permanent_key does not exist.
            StorageIOError: If the atomic move fails.
        """
        ...

    @abstractmethod
    async def resolve_url(
        self,
        permanent_key: PermanentKey,
        *,
        expires_in_seconds: int = 3600,
    ) -> str:
        """Resolve a public or pre-signed URL for direct client access."""
        ...
```

---

## 6. Local Storage Provider Design & Async Filesystem I/O

### 6.1 Directory Partitioning & Initialization Invariant
For local development, automated testing, and self-hosted environments:
```text
storage/
├── tmp/
│   ├── uploads/
│   │   └── {upload_id}.tmp            # Staged in-flight streams (isolated)
│   └── manifests/
│       └── {ingestion_id}.json        # Durable in-flight ingestion manifests
└── models/
    └── {cinema_id}/                   # e.g., '006'
        └── {room_code}/               # e.g., 'CINEMA_01'
            └── v{version_number}/      # e.g., 'v1'
                ├── .promote_{uuid}.tmp # Transient same-volume promotion staging
                ├── model.glb          # Permanent immutable 3D binary model
                └── metadata.json      # Sidecar audit record (SHA-256, timestamps)
```

> [!NOTE]
> **Startup Resolution Invariant:**
> `root_dir.resolve()` is executed strictly once during provider instantiation at application startup. It is **never** invoked synchronously during active request handling, preventing blocking of the active event loop.

### 6.2 Complete Async Filesystem I/O & Bounded Chunk Slicing
To guarantee both event-loop responsiveness and strict memory bounding, incoming network chunks are sliced so that in-memory buffers never exceed the threshold.

#### Honest Memory Complexity Accounting
Peak memory consumption during streaming upload comprises four distinct components:
1. **Upstream Input Chunk Memory ($M_{\text{upstream}}$):** Allocated by the ASGI server / HTTP client when yielding from `request.stream()`. If an upstream client transmits a 5 MB packet in a single ASGI event, $M_{\text{upstream}} \approx 5\text{ MB}$.
2. **Provider-Owned Coalescing Buffer ($M_{\text{buffer}}$):** Maintained in Python heap by `LocalStorageProvider`, strictly bounded to $\le 64\text{ KB}$ (`BUFFER_THRESHOLD = 64 * 1024`).
3. **Temporary Slice Allocation ($M_{\text{slice}}$):** Slices created during buffer filling, bounded to $\le 64\text{ KB}$.
4. **Per-Upload Baseline Overhead ($M_{\text{base}}$):** Python coroutine frame and SHA-256 hasher context ($\approx 4\text{ KB}$).

**Truthful Memory Bound Guarantee:**
$$\text{Memory}_{\text{provider\_heap}} \le 64\text{ KB} + 64\text{ KB} = 128\text{ KB}$$
$$\text{Memory}_{\text{total\_process\_per\_upload}} \le M_{\text{upstream}} + 128\text{ KB}$$
*If and only if* the upstream ASGI server yields chunks bounded to $\le 64\text{ KB}$, total per-upload memory is strictly bounded to $\le 192\text{ KB}$. If the ASGI server yields an arbitrarily large chunk, provider buffers remain capped at 64 KB, but total process memory reflects the raw upstream chunk.

```python
"""LocalStorageProvider Async I/O Implementation Patterns."""

import anyio
import hashlib
import os
import shutil
from pathlib import Path
from typing import AsyncIterator

BUFFER_THRESHOLD = 64 * 1024  # 64 KB coalescing buffer


class LocalStorageProvider(AssetStorageProvider):
    def __init__(self, root_dir: Path):
        # Resolve root_dir once at startup outside active request loops
        self.root_dir = root_dir.resolve()

    async def stage_stream(
        self,
        staging_key: StagingKey,
        stream: AsyncIterator[bytes],
        *,
        max_size_bytes: int | None = None,
    ) -> StagedAssetMetadata:
        target_path = await self._resolve_safe_path(staging_key)
        await anyio.to_thread.run_sync(lambda: os.makedirs(target_path.parent, exist_ok=True))

        hasher = hashlib.sha256()
        total_bytes = 0
        buffer = bytearray()

        # Open exclusively with O_CREAT | O_EXCL to prevent overwriting existing keys
        def _open_exclusive() -> int:
            flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY
            try:
                return os.open(target_path, flags, 0o600)
            except FileExistsError as exc:
                raise StagingKeyCollisionError(f"Staging file {target_path} already exists.") from exc

        fd = await anyio.to_thread.run_sync(_open_exclusive)
        file_obj = await anyio.to_thread.run_sync(os.fdopen, fd, "wb")

        async def _flush_buffer() -> None:
            if buffer:
                bytes_to_write = bytes(buffer)
                buffer.clear()
                await anyio.to_thread.run_sync(file_obj.write, bytes_to_write)

        try:
            async for chunk in stream:
                chunk_len = len(chunk)
                if max_size_bytes is not None and (total_bytes + chunk_len) > max_size_bytes:
                    raise StorageQuotaExceededError(
                        f"Stream exceeded maximum limit of {max_size_bytes} bytes."
                    )
                hasher.update(chunk)
                total_bytes += chunk_len

                # Slice incoming chunk into bounded pieces to prevent buffer blowup
                offset = 0
                while offset < chunk_len:
                    space_left = BUFFER_THRESHOLD - len(buffer)
                    slice_end = min(offset + space_left, chunk_len)
                    buffer.extend(chunk[offset:slice_end])
                    offset = slice_end

                    if len(buffer) >= BUFFER_THRESHOLD:
                        await _flush_buffer()

            await _flush_buffer()
            await anyio.to_thread.run_sync(file_obj.flush)
            await anyio.to_thread.run_sync(os.fsync, file_obj.fileno())
        except BaseException:
            # Task cancellation or error: shield cleanup so handles are never leaked
            with anyio.CancelScope(shield=True):
                await anyio.to_thread.run_sync(file_obj.close)
                await anyio.to_thread.run_sync(lambda: target_path.unlink(missing_ok=True))
            raise
        else:
            await anyio.to_thread.run_sync(file_obj.close)

        return StagedAssetMetadata(
            staging_key=staging_key,
            file_size_bytes=total_bytes,
            sha256_hash=hasher.hexdigest().lower(),
            staged_at=datetime.now(timezone.utc),
        )
```

### 6.3 Crash-Safe Promotion & Durability Analysis
Directly copying bytes into permanent keys is prohibited. Promotion must be crash-safe, atomic, and no-overwrite.

#### Atomic Visibility vs Power-Loss Durability
1. **Atomic Visibility (No Partial Files Ever Visible):**
   - Transient promotion file is created in the destination directory using `os.O_CREAT | os.O_EXCL`: `.promote_{uuid}.tmp`.
   - The transient file is completely written, flushed, and fsync'd.
   - The promotion rename/link operation atomically replaces the directory entry:
     - **POSIX:** `os.link(promo_tmp, permanent_dst)` atomically links `permanent_dst`. If `permanent_dst` exists, it fails with `FileExistsError` without modifying `permanent_dst`. Then `promo_tmp` is unlinked.
     - **Windows:** `os.rename(promo_tmp, permanent_dst)` on NTFS fails with `FileExistsError` if the target exists, providing atomic directory entry movement without replacement.
2. **Crash Durability (Post-Crash Data Survival):**
   - **POSIX:** `LocalStorageProvider` issues `fsync` on the transient file descriptor before promotion. Where supported by the OS and filesystem (ext4, xfs), it opens the parent directory (`os.O_RDONLY`) and issues `fsync(dir_fd)` after promotion to commit the directory entry.
   - **Windows:** NTFS commits metadata changes to the NTFS Change Journal. Python does not support directory-handle `fsync` on Windows. Durability relies on NTFS journal write-through; universal power-loss survival without battery-backed hardware cache is not claimed.

```python
def _sync_promote_file(staging_src: Path, permanent_dst: Path) -> None:
    """Execute crash-safe promotion outside the event loop."""
    if permanent_dst.exists():
        raise AssetAlreadyExistsError(
            f"Permanent asset {permanent_dst} already exists. Overwrite forbidden."
        )

    dest_dir = permanent_dst.parent
    os.makedirs(dest_dir, exist_ok=True)

    promo_tmp = dest_dir / f".promote_{uuid.uuid4().hex}.tmp"
    
    # Open promotion temporary file exclusively
    flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY
    try:
        fd = os.open(promo_tmp, flags, 0o600)
    except FileExistsError as exc:
        raise StorageIOError(f"Temporary promotion collision: {promo_tmp}") from exc

    try:
        with open(staging_src, "rb") as f_src, os.fdopen(fd, "wb") as f_tmp:
            shutil.copyfileobj(f_src, f_tmp, length=BUFFER_THRESHOLD)
            f_tmp.flush()
            os.fsync(f_tmp.fileno())

        if os.name == "posix":
            try:
                os.link(promo_tmp, permanent_dst)
            except FileExistsError as exc:
                raise AssetAlreadyExistsError(f"Asset {permanent_dst} already exists.") from exc
            except OSError as exc:
                raise StorageIOError(f"Hardlink promotion failed: {exc}") from exc
            finally:
                promo_tmp.unlink(missing_ok=True)
            
            # POSIX: fsync parent directory to ensure directory entry durability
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
                raise AssetAlreadyExistsError(f"Asset {permanent_dst} already exists.") from exc
            except OSError as exc:
                raise StorageIOError(f"Windows atomic rename failed: {exc}") from exc
    finally:
        if promo_tmp.exists():
            promo_tmp.unlink(missing_ok=True)
```

### 6.4 Secure Path Inspection & Symlink Traversal Protection
1. **Normalization & Key Validation:**
   Storage keys must be strictly normalized relative paths using forward slashes (`/`). Any backslashes (`\`), drive letters (`C:`), leading slashes, null bytes, or traversal tokens (`..`, `.`) are rejected upfront before any filesystem inspection.
2. **Component Traversal without Symlink Following:**
   The implementation uses `os.lstat` component traversal without following symlinks:
   ```python
   async def _resolve_safe_path(self, relative_key: str) -> Path:
       """Inspect each directory component outside event loop using os.lstat."""
       def _inspect_sync() -> Path:
           parts = Path(relative_key).parts
           current = self.root_dir
           for part in parts:
               current = current / part
               try:
                   stat_res = os.lstat(current)
                   import stat as stat_mod
                   if stat_mod.S_ISLNK(stat_res.st_mode):
                       raise SecurityPathTraversalError(f"Symlink detected in path: {current}")
               except FileNotFoundError:
                   # Component does not exist yet; safe to proceed with creation
                   pass
           
           resolved = current.resolve()
           if not resolved.is_relative_to(self.root_dir):
               raise SecurityPathTraversalError(f"Path escapes root directory: {relative_key}")
           return current

       return await anyio.to_thread.run_sync(_inspect_sync)
   ```
3. **TOCTOU Limitations & Leaf Protection:**
   Component inspection verifies that no symlink exists at the moment of inspection. However, in a theoretical race, a hostile concurrent process with write access to `STORAGE_LOCAL_ROOT` could replace a directory with a symlink between check and open.
   - On POSIX, permanent leaf file opens pass `os.O_NOFOLLOW` to guarantee the final open aborts if the leaf was replaced with a symlink.
   - On Windows, `os.lstat` detects reparse points (symlinks and junctions).
   - **Threat Model Boundary:** Application-level path sanitization defends against user-supplied path traversal attacks. It does **not** claim protection against a hostile local OS process that has unrestricted write permissions to the storage volume. Operating system file permissions (`chmod 0700` / NTFS ACLs) remain the ultimate security boundary.

---

## 7. Future Cloud Object Storage Integration (`S3StorageProvider`)

### 7.1 Architecture & S3 Compatibility
For production deployments, `S3StorageProvider` interfaces with S3-compliant object stores via `aioboto3`:
- **AWS S3:** Backed by CloudFront edge distribution.
- **Cloudflare R2:** Zero egress-fee storage paired with Cloudflare Workers / CDN.
- **MinIO:** High-performance local/on-premise S3-compatible storage.

### 7.2 Staging and Promotion in Object Storage (Nuances & Limitations)
In S3-compatible storage, atomic filesystem renames do not exist:
- **`stage_stream`:** Writes to `s3://{BUCKET}/tmp/uploads/{upload_id}.tmp` using multi-part upload.
- **`promote`:** Executes an S3 `CopyObject` operation. Modern AWS S3 (since August 2024) and Cloudflare R2 support conditional writes via `If-None-Match: "*"` to prevent overwriting existing keys. However, this capability is **not universally supported** across legacy MinIO or private S3 appliances; provider-specific adapters must verify conditional-write support or perform pre-flight `HeadObject` checks under S3 bucket object locking.
- **`discard_staged`:** Calls `DeleteObject` on the staging key.
*Cloud storage implementation remains deferred for Sprint 1B.2.*

---

## 8. Binary GLB Validation Pipeline

The platform enforces a strict two-pass validation pipeline. Container and structural validation must pass before any asset can be promoted or registered in the database.

```
Incoming Upload Stream
        │
        ▼
┌────────────────────────────────────────────────────────┐
│ Pass 1: Streaming Staging & SHA-256 Computation        │
│ - Stream byte chunks into staging (.tmp)               │
│ - Accumulate SHA-256 digest on-the-fly                 │
│ - Enforce MAX_ASSET_SIZE_BYTES budget ceiling          │
│ - Fsync staging file to disk                           │
└──────────────────────────┬─────────────────────────────┘
                           │
                           ▼
┌────────────────────────────────────────────────────────┐
│ Pass 2: Two-Tier Binary & Structural Validation        │
│                                                        │
│  [Tier 1: Container Integrity Validation]              │
│  - 12-byte container header (Magic 0x46546C67, Ver 2)  │
│  - Total declared length == actual byte count          │
│  - Chunk 0 position, type (0x4E4F534A), length         │
│  - 4-byte chunk boundary alignment & padding           │
│  - Rejection of unknown / extra vendor chunks          │
│                                                        │
│  [Tier 2: glTF Structural Validation]                  │
│  - Chunk 0 UTF-8 decoding with resource ceiling (5 MB) │
│  - Required metadata check: asset.version == "2.0"      │
│  - Semantic version comparison on asset.minVersion     │
│  - Scene, node, and mesh manifest array validation      │
└──────────────────────────┬─────────────────────────────┘
                           │
                           ▼
┌────────────────────────────────────────────────────────┐
│ Tier 3: Visual & Geometry Validation (OUT OF SCOPE)    │
│ - Polygon counts, draw calls, PBR shaders, textures    │
│ - Spatial seat anchor alignment & CGV seat mapping     │
│ [Deferred to Modeler Pipeline / Sprint 1B.3]           │
└────────────────────────────────────────────────────────┘
```

### 8.1 Tier 1: Container Integrity Validation & Chunk Ordering
In accordance with the official **Khronos glTF 2.0 Binary Container Specification**:
1. **12-Byte Binary Container Header:**
   - Bytes 0–3: `magic` (uint32) must be `0x46546C67` (ASCII string `"glTF"`).
   - Bytes 4–7: `version` (uint32) must be strictly `2`. glTF 1.0 or versions > 2 are rejected.
   - Bytes 8–11: `length` (uint32) declared total file length in bytes. Must match the exact byte count accumulated during streaming.
2. **Strict Chunk Sequence & Supported Subset:**
   - **Chunk 0:** MUST begin at byte offset 12 and MUST be JSON (`0x4E4F534A`).
   - **Chunk 1 (Optional):** If present, MUST immediately follow Chunk 0 and MUST be BIN (`0x004E4942`).
   - **Unsupported Extra Chunks:** Any additional chunks beyond Chunk 0 and Chunk 1 are **intentionally rejected** with `GLBValidationError` to prevent steganography, uninspected data smuggling, or parser differential vulnerabilities.
3. **4-Byte Chunk Alignment & Padding Rules:**
   - `chunkLength` is a multiple of 4 bytes and includes padding bytes.
   - JSON chunk data must be padded with trailing ASCII space characters (`0x20`).
   - Total file length must satisfy:
     $$\text{total\_length} = 12 + 8 + \text{chunk0\_length} + (8 + \text{chunk1\_length if present})$$

### 8.2 Tier 2: glTF Structural Validation
1. **Resource Limits for JSON Parsing:**
   - Chunk 0 JSON content is verified to not exceed `MAX_JSON_CHUNK_BYTES` (default 5 MB) prior to JSON parsing. This prevents memory exhaustion and parser bomb attacks.
2. **UTF-8 Decoding & Syntax Check:**
   - The JSON byte buffer (stripped of trailing `0x20` padding) must decode strictly as UTF-8 and parse into a valid JSON object.
3. **Required glTF 2.0 Metadata & Semantic Version Parsing:**
   - Root JSON MUST contain an `"asset"` object.
   - `asset["version"]` MUST be the string `"2.0"`.
   - If `asset.minVersion` is present, it must be parsed as a **semantic version tuple** (`tuple(map(int, v.split(".")))`), NOT a lexicographic string. If `minVersion > (2, 0)`, it is rejected.
4. **Manifest Sanity:**
   - If present, `"scenes"`, `"nodes"`, and `"meshes"` must be valid arrays.

### 8.3 Tier 3: Visual & Geometry Validation (Scope & Limits)
> [!WARNING]
> **Strict Limits of Validator Guarantees:**
> Passing Tiers 1 and 2 verifies container binary boundaries, declared lengths, and JSON asset syntax. It does **NOT** guarantee:
> - Complete glTF semantic correctness (e.g., accessor bounds, buffer view offsets, valid node graphs).
> - Successful WebGL or Three.js runtime rendering (corrupt vertex buffers, unsupported extensions, or missing textures can still cause WebGL parser errors).
> - Visual realism, auditorium scale, lighting, or camera line-of-sight.
> - Presence or correct positioning of spatial seat anchors (`A1`, `B5`, etc.).
> Deep geometry and visual validation is explicitly **out of scope** for storage ingestion and is deferred to modeler tools in Sprint 1B.3.

---

## 9. Atomicity, Crash Recovery & Reconciliation

### 9.1 The Disconnected Failure Domains
PostgreSQL transactions and storage provider operations belong to completely independent failure domains without 2PC. 

The architecture accepts this physical reality and manages failure modes through **staged writes, crash-safe promotion, commit-ambiguity resolution, and authoritative relational row locking**.

### 9.2 Crash Window Analysis & Ambiguous Commit Handling

| Crash / Failure Window | State at Point of Failure | System Impact | Automated Recovery Action |
| :--- | :--- | :--- | :--- |
| **Window 1: Stream Staging Failure** | Network drops or aborts during `stage_stream()`. | Incomplete `.tmp` file left in `storage/tmp/`. | Cleaned up in `finally` with `anyio.CancelScope(shield=True)`. Stale files purged by Reconciler. |
| **Window 2: Validation Failure** | Upload succeeds, but GLB header or chunk alignment fails. | Staged `.tmp` file in `storage/tmp/`. | `discard_staged()` called immediately. Client receives `400 Bad Request`. |
| **Window 3: Confirmed DB Rollback** | DB raises explicit rollback (e.g. `IntegrityError`, lock timeout). Rollback is 100% confirmed. | Permanent file exists on disk, but DB transaction is confirmed aborted. | **Safe Immediate Compensation:** Permanent asset is moved to quarantine or deleted and staging discarded. |
| **Window 4: Ambiguous DB Commit Outcome** | `session.commit()` raises connection drop, network timeout, or server restart. Outcome is UNCERTAIN. | Permanent file exists on disk; DB record may or may not be committed. | **BANNED: Immediate deletion.** Fresh DB session queries `room_model_versions`. If record exists: commit succeeded! If uncertain: **Asset is preserved.** Reconciler coordinates later. |
| **Window 5: Power Loss Before DB Commit** | Power loss occurs after `promote()` but before `session.commit()`. | Permanent file exists on disk without DB record. | Ingestion manifest marks state `PROMOTED`. Reconciler detects expired lease, acquires parent room row lock, confirms no DB record, and safely quarantines. |

### 9.3 Ingestion Workflow & Commit Ambiguity Resolution Sequence
```mermaid
sequenceDiagram
    autonumber
    actor Client as Admin Client
    participant Svc as RoomAssetService
    participant Store as AssetStorageProvider
    participant Val as GLBValidator
    participant DB as Postgres Session

    Client->>Svc: upload_asset(room_id, model_id, stream)
    
    rect rgb(240, 245, 255)
        Note over Svc,Store: Pass 1: Staging & Manifest Creation
        Svc->>Svc: Create IngestionManifest(state=RECEIVING)
        Svc->>Store: stage_stream(staging_key, stream)
        Store-->>Svc: StagedAssetMetadata(staging_key, sha256)
        Svc->>Svc: Update IngestionManifest(state=STAGED)
    end

    rect rgb(255, 245, 240)
        Note over Svc,Val: Pass 2: GLB Binary Validation
        Svc->>Val: validate_staged_asset(staging_key)
        Val-->>Svc: GLBValidationResult(version=2, chunks_ok)
        Svc->>Svc: Update IngestionManifest(state=VALIDATED)
    end

    rect rgb(240, 255, 240)
        Note over Svc,DB: Phase 3: Relational Transaction & Promotion
        Svc->>DB: BEGIN TRANSACTION
        Note over Svc,DB: Mandatory Lock Invariant: Lock parent cinema_rooms.id
        Svc->>DB: SELECT id FROM cinema_rooms WHERE id = :room_id FOR UPDATE
        Svc->>DB: Allocate next version_number
        Svc->>Svc: Update IngestionManifest(state=PROMOTING, permanent_key)
        Svc->>Store: promote(staging_key, permanent_key)
        Svc->>Svc: Update IngestionManifest(state=PROMOTED)
        
        alt Commit Acknowledged Succeeded
            Svc->>DB: INSERT room_model_versions (status='DRAFT', ...)
            Svc->>DB: COMMIT (holds room lock until committed)
            Svc->>Svc: Update IngestionManifest(state=DB_COMMITTED)
            Svc->>Store: discard_staged(staging_key)
            Svc-->>Client: 201 Created (RoomModelVersion)
        else Confirmed Rollback (e.g. Unique Violation)
            Svc->>DB: ROLLBACK (Confirmed)
            Note over Svc,Store: Safe Compensation (Confirmed Abort)
            Svc->>Store: quarantine_asset(permanent_key, quarantine_dir)
            Svc->>Store: discard_staged(staging_key)
            Svc-->>Client: 409 Conflict
        else Ambiguous Commit Outcome (Timeout / Disconnect)
            Note over Svc: Commit outcome uncertain! DO NOT delete asset!
            Svc->>DB: Open Fresh Session -> Query room_model_versions
            alt Record Exists in DB (Commit actually succeeded)
                Svc->>Svc: Update IngestionManifest(state=DB_COMMITTED)
                Svc-->>Client: 200 / 201 OK
            else Record Does Not Exist
                Note over Svc: Still uncertain -> Preserve Asset on Disk
                Svc->>Svc: Mark Manifest UNCERTAIN -> Defer to Reconciler
                Svc-->>Client: 503 Service Unavailable (Retry Safe)
            end
        end
    end
```

### 9.4 Authoritative Concurrency & Manifest Coordination Protocol

#### 9.4.1 Atomic File Persistence vs Concurrent Update Serialization
It is critical to distinguish between two different concurrency properties:
1. **Atomic File Persistence:** Achieved via writing to a unique temporary file (`.manifest_{id}_{nonce}.tmp`), flushing, calling `os.fsync`, and executing `os.replace`. This guarantees that readers never observe a corrupted or partially written JSON document.
2. **Concurrent Update Serialization:** `os.replace` **does NOT provide compare-and-swap (CAS) semantics**. If Worker A and Worker B concurrently read state `STAGED`, both compute new states, and both call `os.replace`, Worker B will silently overwrite Worker A's update ("lost update").

#### 9.4.2 Authoritative Coordination Architecture Decision
To prevent lost updates and coordinate multiple Uvicorn workers safely:
- **Authoritative Coordinator:** **PostgreSQL transaction row locks on `cinema_rooms.id`** act as the authoritative coordinator governing all model version creation and reconciliation for a screening room.
- **Durable Operational Metadata:** Filesystem manifests store local in-flight parameters (staging keys, timestamps, hashes) so that crashed processes can be audited and cleaned up. Manifests do **not** claim to provide standalone distributed CAS.
- **Stale Uploader Fencing:** Uploaders verify their active connection to the database. If an uploader's database connection drops, its transaction is automatically aborted by PostgreSQL, releasing the row lock and rolling back any uncommitted version row. The uploader is thus fenced from committing.

#### 9.4.3 Canonical Parent-Room Row-Lock Invariant (ADR 6)
To eliminate the uploader–reconciler race, all operations are coordinated on the single canonical lock identity: **`cinema_rooms.id` (UUID)**.

##### Mandatory Locking Invariants:
1. **Uploader Invariant:** Every uploader **MUST** acquire the exclusive row lock on the parent room before promoting the asset:
   ```sql
   SELECT id FROM cinema_rooms WHERE id = :room_id FOR UPDATE;
   ```
2. **Lock Duration:** The uploader **MUST hold this lock continuously** across asset promotion, version record insertion, and transaction `COMMIT` or `ROLLBACK`.
3. **Reconciler Invariant:** Before the reconciler can quarantine any permanent asset, it **MUST acquire the exact same row lock** on `cinema_rooms.id`:
   ```sql
   SELECT id FROM cinema_rooms WHERE id = :resolved_room_id FOR UPDATE;
   ```
4. **Canonical Identity Resolution:** The reconciler extracts `cinema_id` and `room_code` from the asset path (`models/{cinema_id}/{room_code}/v{version}/model.glb`) and resolves the canonical `cinema_rooms.id` from PostgreSQL under row lock.
5. **Universal Enforcement:** Every code path creating a room model version (including administrative tools) must adhere to this row-locking protocol.
6. **Quarantine Under Lock:** The physical movement of an orphan asset to quarantine occurs **while holding the row lock**.
7. **Fail-Closed on Database Disconnection:** If PostgreSQL is unreachable, the reconciler **MUST fail closed** and preserve all assets.

##### Specific Races Prevented by this Invariant:
- **Prevents:** The reconciler observing an uncommitted version in-flight and prematurely quarantining the asset before commit.
- **Prevents:** Concurrent version-number collisions between two uploaders targeting the same room.
- **Separate Manifest Coordination Required For:** Abandoned temporary staging files in `storage/tmp/uploads/` where no permanent key was allocated and no database transaction was opened.

#### 9.4.4 Atomic Worker Claim & Recovery
To coordinate multiple background reconciler workers scanning for abandoned files:
- Workers create an exclusive claim file: `manifests/{id}.claim_{worker_id}` opened with `O_CREAT | O_EXCL`.
- If the claim file already exists, another worker owns the candidate; the runner skips it.
- **Crash Recovery:** Claim files record an ISO timestamp. If a worker crashes, claims older than 15 minutes are considered abandoned and can be reclaimed by subsequent workers.

#### 9.4.5 Safe Quarantine Protocol
An asset is moved to quarantine **only** when all of the following conditions are met:
1. The manifest lease has expired, and the reconciler has acquired the worker claim file.
2. The reconciler holds the `FOR UPDATE` row lock on the canonical `cinema_rooms.id` in PostgreSQL.
3. A fresh query under the row lock confirms zero references in `room_model_versions`, `room_model_publications`, and `snapshot_room_contexts`.
4. The asset file age exceeds `PERMANENT_ORPHAN_GRACE_PERIOD_SECONDS` (1 hour) as a secondary safeguard.
5. The file is moved to `storage/quarantine/{YYYYMMDD}/` with an audit sidecar containing the original path, timestamp, and SHA-256 digest, ensuring the action is 100% reversible.

---

## 10. Asset Delivery Authorization & Access Rules

### 10.1 Decoupling Lifecycle Status from Publication State
The platform enforces a strict separation between:
1. **Model Version Lifecycle Status (`room_model_versions.status`):** `DRAFT`, `VALIDATED`, `REJECTED`, `DEPRECATED`.
2. **Room Publication State (`room_model_publications`):** An independent relational record associating a physical `cinema_room` with a specific `room_model_version` where `is_current = True`.

`PUBLISHED` is not a version lifecycle status.

### 10.2 Delivery Access Control Matrix

| Version Status | Publication State | Public Web Client Access | Authorized Operator / Modeler Access | Cache-Control Header |
| :--- | :--- | :--- | :--- | :--- |
| **`DRAFT`** | Unpublished | **DENIED (`403 Forbidden`)** | **ALLOWED (`200 OK`)** | `private, no-cache` |
| **`REJECTED`** | Unpublished | **DENIED (`404 Not Found`)** | **DENIED (`404 Not Found`)** | `no-store` |
| **`VALIDATED`** | Unpublished | **DENIED (`403 Forbidden`)** | **ALLOWED (`200 OK`)** | `private, no-cache` |
| **`VALIDATED`** | **Published (`is_current = True`)** | **ALLOWED (`200 OK`)** | **ALLOWED (`200 OK`)** | `public, max-age=31536000, immutable` |
| **`DEPRECATED`** | Historical Publication | **CONDITIONAL (`200 OK` / `403`)**<br>Permitted ONLY if verified against a valid historical snapshot query AND signed capability token. | **ALLOWED (`200 OK`)** | `public, max-age=31536000, immutable` |

### 10.3 Complete Historical Asset Authorization Protocol & Capability Tokens

#### 10.3.1 Relational Authorization Query
For `DEPRECATED` assets, access is verified against the actual database schema:

```python
async def verify_historical_snapshot_asset_access(
    session: AsyncSession,
    *,
    snapshot_id: UUID,
    room_id: UUID,
    requested_version_id: UUID,
    expected_asset_uri: str,
    storage_metadata: StoredAssetMetadata,
) -> bool:
    """Authorize historical DEPRECATED asset delivery against immutable snapshot context."""
    # 1. Query SnapshotRoomContextRecord with joins to snapshot, publication, and model version
    stmt = (
        select(
            SnapshotRoomContextRecord,
            CGVSourceSnapshotRecord,
            RoomModelVersionRecord,
            RoomModelPublicationRecord,
        )
        .join(
            CGVSourceSnapshotRecord,
            SnapshotRoomContextRecord.source_snapshot_id == CGVSourceSnapshotRecord.id,
        )
        .join(
            RoomModelVersionRecord,
            SnapshotRoomContextRecord.resolved_model_version_id == RoomModelVersionRecord.id,
        )
        .join(
            RoomModelPublicationRecord,
            SnapshotRoomContextRecord.publication_id == RoomModelPublicationRecord.id,
        )
        .where(
            SnapshotRoomContextRecord.source_snapshot_id == snapshot_id,
            SnapshotRoomContextRecord.resolved_room_id == room_id,
            SnapshotRoomContextRecord.resolved_model_version_id == requested_version_id,
            SnapshotRoomContextRecord.resolution_status == "RESOLVED",
        )
    )
    result = await session.execute(stmt)
    row = result.first()
    if row is None:
        return False  # Mismatched or unresolved context

    context, snapshot, version, publication = row

    # 2. Strict status check: Only DEPRECATED assets may use this historical branch
    if version.status != ModelVersionStatus.DEPRECATED:
        return False

    # 3. Verify version room binding
    if version.room_id != room_id:
        return False

    # 4. Require non-null publication reference belonging to exact room and version
    if context.publication_id is None or publication is None:
        return False
    if publication.room_id != room_id or publication.model_version_id != requested_version_id:
        return False

    # 5. Temporal consistency: effective_to is an EXCLUSIVE upper boundary
    # Publication must have been effective when the snapshot was captured
    if publication.effective_from > snapshot.created_at:
        return False
    if publication.effective_to is not None and snapshot.created_at >= publication.effective_to:
        return False

    # 6. Verify asset URI and physical storage metadata
    if version.asset_uri != expected_asset_uri:
        return False
    if version.asset_sha256 != storage_metadata.sha256_hash:
        return False
    if version.asset_file_size_bytes != storage_metadata.file_size_bytes:
        return False

    return True
```

#### 10.3.2 Capability Token Contract
Possession of a UUID `snapshot_id` alone is **not** proof of client authorization. Public historical delivery requires a cryptographically signed **Snapshot Capability Token**:

1. **Payload Structure:**
   ```json
   {
     "sub": "snapshot_asset_access",
     "snapshot_id": "550e8400-e29b-41d4-a716-446655440000",
     "room_id": "7fa8...11a",
     "version_id": "b4a1...29d",
     "iat": 1763910000,
     "exp": 1763917200
   }
   ```
2. **Signature & Verification:**
   - Token format: `base64url(header).base64url(payload).signature`
   - Generated using `HMAC-SHA256` keyed with `SNAPSHOT_CAPABILITY_SECRET`.
   - Verified via **constant-time comparison** (`hmac.compare_digest`).
   - Tokens with expired timestamps (`exp < now()`) or mismatched `snapshot_id`/`version_id` are rejected immediately with `401 Unauthorized`.
3. **Secret Management:**
   - `SNAPSHOT_CAPABILITY_SECRET` is configured via environment settings.
   - Supports key rotation through an optional `kid` header field in the token.

### 10.4 Administrative Authorization Limitation & Interim Hook
> [!IMPORTANT]
> **Current Platform Authorization Limitation:**
> The existing platform foundation (Sprint 1A through 1B.1) does not yet possess a user authentication, user management, or Role-Based Access Control (RBAC) subsystem. Endpoints in Sprint 1A are completely read-only public catalog queries.
>
> Asset upload (`POST /api/v1/rooms/{id}/models/{id}/versions/upload`) mutates cinema digital twin models and must not be exposed to the public internet without protection.

#### Interim Authorization Architecture:
In Sprint 1B.2, an administrative dependency `verify_admin_authorization` is introduced in `src/app/api/dependencies.py`:
- **Development & Testing:** Checks for a pre-configured header `X-Admin-Api-Key` matching `ADMIN_API_KEY` in `Settings`. If missing or invalid, raises `HTTP 401 Unauthorized`.
- **Production Integration Path:** In future administrative sprints, `verify_admin_authorization` will be replaced with OAuth2 / JWT bearer token verification (verifying roles `CINEMA_OPERATOR` or `SYSTEM_ADMIN`) without modifying service layer interfaces or database schemas.

---

## 11. Security Architecture & Threat Mitigation

| Threat Vector | Severity | Mitigation Strategy |
| :--- | :--- | :--- |
| **Path Traversal (`../`)** | Critical | Server-derived storage keys. Forward slash normalization. Component-by-component traversal inspection with `os.lstat` (`follow_symlinks=False`). Traversal tokens rejected upfront. |
| **Event Loop Blocking (Denial of Service)** | High | All filesystem I/O offloaded to AnyIO worker threads with strictly bounded 64 KB chunk slicing. |
| **Memory Exhaustion via Huge Uploads** | High | Hard ceiling (`MAX_ASSET_SIZE_BYTES`, default 50 MB) enforced on-the-fly. Slicing algorithm bounds provider buffer memory to $\le 64\text{ KB}$ regardless of network packet size. |
| **JSON Parser Bomb in glTF Header** | High | Chunk 0 length verified $\le 5\text{ MB}$ (`MAX_JSON_CHUNK_BYTES`) prior to parsing. Non-compliant assets rejected. |
| **Silent In-Place File Overwrite** | Critical | Safe atomic promotion using same-volume temporary file created exclusively (`O_CREAT | O_EXCL`) and atomic no-overwrite link/rename. |
| **Uploader–Reconciler Race** | Critical | Reconciler synchronizes with in-flight uploaders by acquiring PostgreSQL `SELECT ... FOR UPDATE` row locks on canonical `cinema_rooms.id` prior to quarantine. |
| **Ambiguous Commit Asset Deletion** | Critical | Banned immediate asset deletion on ambiguous commit exceptions. Fresh-session DB verification and asset preservation under uncertainty. |
| **Unauthorized Historical Asset Access** | High | Relational verification requiring non-null publication and signed HMAC-SHA256 capability tokens with constant-time verification. |

---

## 12. Proposed Codebase Architecture for Sprint 1B.2

```text
cgv-mcp/
├── src/
│   └── app/
│       ├── core/
│       │   └── config.py                     # [Sprint 1B.2.2] Added storage settings
│       ├── storage/                          # [Sprint 1B.2.2] Storage Subsystem
│       │   ├── __init__.py
│       │   ├── base.py                       # AssetStorageProvider ABC & key/metadata types
│       │   ├── exceptions.py                 # Storage-specific domain exceptions
│       │   ├── local.py                      # LocalStorageProvider implementation (async-safe)
│       │   ├── s3.py                         # S3StorageProvider (cloud interface stub)
│       │   └── factory.py                    # get_storage_provider() dependency factory
│       ├── services/
│       │   └── rooms/
│       │       ├── models.py                 # Existing domain models
│       │       ├── asset_validator.py        # [Sprint 1B.2.3] GLB binary validator
│       │       ├── asset_service.py          # [Sprint 1B.2.4] Orchestration & compensation
│       │       └── reconciler.py             # [Sprint 1B.2.4] Row-lock reconciler
│       ├── api/
│       │   ├── dependencies.py               # Injected storage provider & admin auth hook
│       │   └── routes/
│       │       └── room_models.py            # [Sprint 1B.2.5] Upload & delivery endpoints
└── tests/
    ├── test_asset_storage_local.py           # [Sprint 1B.2.2] Local storage unit tests
    ├── test_glb_validator.py                 # [Sprint 1B.2.3] GLB binary parsing tests
    └── test_room_asset_service.py            # [Sprint 1B.2.4] Concurrency, staging & compensation
```

---

## 13. API Specification Proposals

### 13.1 Upload Model Version Asset
- **Endpoint:** `POST /api/v1/rooms/{room_id}/models/{model_id}/versions/upload`
- **Security:** Protected by `verify_admin_authorization` (`X-Admin-Api-Key` or bearer token).
- **Content-Type:** `multipart/form-data`
- **Request Form Parameters:**
  - `file`: UploadFile (binary GLB stream).
  - `coordinate_system`: JSON string (optional, defaults to `{"up": "+Y", "forward": "-Z", "unit": "meter"}`).
  - `geometry_metadata`: JSON string (optional, notes, exporter metadata).
- **Responses:**
  - `201 Created`: Returns newly created `RoomModelVersion` domain schema (status `DRAFT`).
  - `400 Bad Request`: Corrupt GLB header, misaligned chunks, or invalid glTF version.
  - `401 Unauthorized`: Missing or invalid admin authorization.
  - `404 Not Found`: `room_id` or `model_id` does not exist.
  - `413 Payload Too Large`: Upload exceeds size limit.
  - `409 Conflict`: Concurrency conflict or asset version collision.

### 13.2 Asset Streaming / Download
- **Endpoint:** `GET /api/v1/rooms/assets/{cinema_id}/{room_code}/{version}/model.glb`
- **Query Parameters (Optional):**
  - `snapshot_id`: Required when accessing `DEPRECATED` historical assets.
  - `capability_token`: Required when accessing `DEPRECATED` historical assets via public client.
- **Access Authorization:**
  - Validates that the requested version is `VALIDATED` AND currently published (`is_current = True`), OR valid historical `DEPRECATED` via snapshot verification and capability token.
  - Anonymous access permitted for published assets.
- **Headers Handled:**
  - `Range: bytes=start-end` (supports chunked 3D progressive loading in Three.js).
  - `If-None-Match: "{etag}"` (returns `304 Not Modified` if cached).
- **Response Headers:**
  - `Content-Type: model/gltf-binary`
  - `Cache-Control: public, max-age=31536000, immutable` (for published assets)
  - `ETag: "{sha256_hash}"`
  - `Accept-Ranges: bytes`

---

## 14. Testing & Quality Assurance Plan

### 14.1 Unit Testing Specifications (`test_glb_validator.py`)
1. **Valid Minimal GLB:** 12-byte header + Chunk 0 JSON with 4-byte padding + `asset.version == "2.0"` -> Success.
2. **Invalid Magic Bytes:** Header containing `0x12345678` -> Raises `GLBValidationError`.
3. **Unsupported Container Version:** Header specifying version 1 or 3 -> Raises `GLBValidationError`.
4. **Length Mismatch:** Declared length != actual byte count -> Raises `GLBValidationError`.
5. **Misaligned Chunks:** Chunk length not a multiple of 4 bytes -> Raises `GLBValidationError`.
6. **Unsupported Extra Chunks:** Valid GLB with extra vendor chunk 2 -> Raises `GLBValidationError`.
7. **JSON Chunk Oversized:** Chunk 0 > 5 MB -> Raises `GLBValidationError`.
8. **Semantic `minVersion` Check:** `asset.minVersion == "2.1"` -> Raises `GLBValidationError`.

### 14.2 Storage Provider Testing Specifications (`test_asset_storage_local.py`)
1. **Staging & Promotion:** Stream to staging -> promote to permanent -> verify file at destination and staging discarded.
2. **Crash-Safe Temporary Promotion:** Verify promotion creates `.promote_*.tmp` on destination volume and does not copy directly to destination key.
3. **Overwrite Rejection:** Attempt to promote to an already existing permanent key -> raises `AssetAlreadyExistsError`.
4. **Byte Range Streaming:** Request byte range 100–250 -> verify sliced byte sequence without reading entire file.
5. **Path Traversal Attack Resistance:** Attempt staging or permanent operations with `../../etc/passwd` -> raises `SecurityPathTraversalError`.
6. **Component Symlink Detection:** Place a symlink inside a test directory component -> verify `_resolve_safe_path` detects and rejects it without following.
7. **Large Incoming Chunk Slicing:** Supply a single 5 MB chunk -> verify provider buffer memory never exceeds 64 KB and slice loop processes correctly.
8. **Staging Key Collision:** Pass an existing staging key -> raises `StagingKeyCollisionError`.
9. **Promotion Temp Collision:** Simulate existing `.promote_*.tmp` file -> raises `StorageIOError` and cleans up safely.
10. **Startup Resolution Invariant:** Verify `root_dir.resolve()` is executed at initialization, not during request handling.

### 14.3 Integration, Concurrency & Failure Testing Specifications (`test_room_asset_service.py`)
1. **Concurrent Manifest State Updates:** Multiple workers write manifest states concurrently -> verify atomic file replacement ensures no partial or corrupt JSON reads.
2. **Stale Worker Manifest Update Rejection:** Worker with outdated state attempts update -> rejected or overwritten cleanly without corrupting valid states.
3. **Concurrent Lease Renewal and Claim:** Lease renewal occurs simultaneously with claim attempt -> claim succeeds only if lease expired.
4. **Uploader Acquiring Room Lock Before Promotion:** Verify uploader holds `SELECT id FROM cinema_rooms WHERE id = :room_id FOR UPDATE` before executing storage promotion.
5. **Reconciler Blocked While Uploader Holds Lock:** Verify reconciler lock attempt waits for uploader transaction completion.
6. **Reconciler Acquiring Room Lock After Rollback:** Uploader rolls back -> reconciler acquires lock -> confirms zero DB references -> safely quarantines asset.
7. **Reconciler Preserving Asset After Commit:** Uploader commits -> reconciler acquires lock -> sees committed version -> skips quarantine and preserves asset.
8. **PostgreSQL Unavailable During Reconciliation:** Simulate database disconnection during reconciler run -> verify reconciler fails closed and preserves all assets.
9. **Historical Context with NULL `publication_id`:** Query `DEPRECATED` asset where context has `publication_id = NULL` -> returns `403 Forbidden`.
10. **Historical Context with Mismatched Version Room ID:** Context version points to room A, request presents room B -> returns `403 Forbidden`.
11. **Unresolved Historical Room Context:** Snapshot context with `resolution_status != 'RESOLVED'` -> returns `403 Forbidden`.
12. **Invalid, Expired or Mismatched Capability Token:** Presentation of tampered signature, expired timestamp, or mismatched snapshot/version -> returns `401 Unauthorized`.
13. **Temporal Validity with Boundary Comparison:** Test snapshot timestamp equal to `effective_to` (exclusive upper boundary) -> correctly rejected with `403 Forbidden`.
14. **Upstream Chunk Substantially Larger than 64 KB:** Stream delivers 2 MB chunk -> provider-owned buffer remains bounded to $\le 64\text{ KB}$.
15. **Permanent Asset Deletion Rejection:** Attempt to delete or quarantine an asset referenced by ANY model version, publication, or snapshot -> operation rejected.
16. **Ambiguous Commit Outcome Asset Preservation:** Network timeout during commit acknowledgment -> asset preserved on disk, fresh session verifies state.

> [!NOTE]
> **Test Status Calibration:**
> The 16 test cases above represent **detailed test specifications** designed for implementation in Sprints 1B.2.2 through 1B.2.5. They are **not yet executed**. The current passing test suite represents the 110 baseline tests established in Sprint 1A and Sprint 1B.1.

---

## 15. Architectural Decision Records (ADRs)

### ADR 1: Explicit Staging and Promotion vs Direct Permanent Writes
- **Decision:** Storage provider explicitly segregates ephemeral staging (`stage_stream`) from immutable permanent keys (`promote`).
- **Rationale:** Staging isolates unverified, potentially malformed or interrupted uploads. Direct writes to permanent keys risk corrupting version spaces or leaving partial files.

### ADR 2: Two-Pass Validation Architecture
- **Decision:** The platform uses a two-pass architecture: Pass 1 streams, slices, and hashes incoming chunks into staging; Pass 2 validates binary container integrity from the staged file.
- **Rationale:** Eliminates premature architectural complexity. Buffering in staging guarantees the full file is present and fsync'd before parsing chunk offsets, preventing memory spikes while avoiding fragile multi-tee stream abstractions.

### ADR 3: Async Thread-Pool Offloading with Bounded Chunk Slicing
- **Decision:** All synchronous filesystem calls in `LocalStorageProvider` are delegated to AnyIO worker threads with strictly sliced 64 KB coalescing buffers.
- **Rationale:** Prevents blocking the FastAPI asyncio event loop while eliminating worker thread thrashing caused by small byte fragments.

### ADR 4: Exclusive Collision Checking vs Silent Overwrite
- **Decision:** Permanent asset promotion strictly rejects overwriting an existing key (`AssetAlreadyExistsError`).
- **Rationale:** Published digital twin assets are immutable historical records. Overwriting an asset silently breaks historical booking snapshot integrity.

### ADR 5: Commit-Ambiguity Asset Preservation
- **Decision:** When a database commit outcome is uncertain, the application preserves the permanent asset on disk and defers resolution to fresh-session verification and manifest reconciliation.
- **Rationale:** Deleting a permanent asset on an unconfirmed commit risks destroying an asset that was actually committed in PostgreSQL, corrupting digital twin integrity.

### ADR 6: Authoritative Parent-Room Row-Lock Synchronization
- **Decision:** The application standardizes on `cinema_rooms.id` as the canonical lock identity. Both uploader and background reconciler must acquire `SELECT id FROM cinema_rooms WHERE id = :room_id FOR UPDATE` before promoting or quarantining an asset.
- **Rationale:** Leverages PostgreSQL's transactional ACID lock manager to authoritatively coordinate uploader and reconciler operations, completely eliminating the uncommitted-transaction race condition.

---

## 16. Phased Implementation Roadmap (Sprint 1B.2)

```mermaid
gantt
    title Sprint 1B.2 Asset Storage Implementation Schedule
    dateFormat  YYYY-MM-DD
    section Sprint 1B.2.1
    Architecture & Storage Design Document (v1.5) :done, 2026-11-23, 1d
    section Sprint 1B.2.2
    Storage Provider Subsystem (Local & Interface) :active, 2026-11-24, 1d
    section Sprint 1B.2.3
    Binary GLB Validation & Streaming Pipeline :2026-11-25, 1d
    section Sprint 1B.2.4
    Service Orchestration & Row-Lock Reconciliation :2026-11-26, 1d
    section Sprint 1B.2.5
    Upload/Delivery API Endpoints & Verification :2026-11-27, 1d
```

| Sub-Sprint | Focus Areas | Deliverables |
| :--- | :--- | :--- |
| **Sprint 1B.2.1 (Current)** | Architecture Design & Final Review (v1.5) | `docs/SPRINT_1B_2_1_ASSET_STORAGE_DESIGN.md` |
| **Sprint 1B.2.2** | Storage Subsystem | `src/app/storage/{base,local,exceptions,factory}.py`, `test_asset_storage_local.py` |
| **Sprint 1B.2.3** | Binary GLB Validator | `src/app/services/rooms/asset_validator.py`, `test_glb_validator.py` |
| **Sprint 1B.2.4** | Service, Manifest & Reconciler | `src/app/services/rooms/asset_service.py`, `reconciler.py`, `test_room_asset_service.py` |
| **Sprint 1B.2.5** | API & Delivery Endpoints | `src/app/api/routes/room_models.py`, Integration verification |

---

## 17. Architecture Review Checklist

| Mandatory Requirement | Status | Concrete Design Evidence | Explicit Safety Invariant | Corresponding Test Specification | Remaining Limitation / Assumption |
| :--- | :---: | :--- | :--- | :--- | :--- |
| **1. Atomic Manifest Persistence** | **ADDRESSED** | Sec 9.4.1 | Write to unique `.tmp` + flush + `fsync` + atomic `os.replace` + POSIX dir `fsync`. | Sec 14.3 (Tests 1, 2) | Provides atomic visibility; does NOT provide compare-and-swap (CAS). |
| **2. Authoritative Concurrency Coordination** | **ADDRESSED** | Sec 9.4.2, 9.4.3, ADR 6 | PostgreSQL `cinema_rooms.id FOR UPDATE` row locking coordinates uploader and reconciler. | Sec 14.3 (Tests 4, 5, 6, 7) | Requires PostgreSQL to be reachable during reconciliation. |
| **3. Canonical Row-Lock Invariant** | **ADDRESSED** | Sec 9.4.3 | Uploader holds lock across promotion and commit; reconciler holds same lock before quarantine. | Sec 14.3 (Tests 4, 5, 7) | Lock identity is strictly `cinema_rooms.id` (UUID). |
| **4. Fail-Closed on DB Disconnect** | **ADDRESSED** | Sec 9.4.3 | Reconciler aborts and preserves assets if PostgreSQL connection fails. | Sec 14.3 (Test 8) | Temporary orphans remain on disk until DB connectivity is restored. |
| **5. Historical Snapshot Authorization** | **ADDRESSED** | Sec 10.3.1 | Multi-table join requiring `RESOLVED` status, non-null publication, exact room/version, exclusive `effective_to`. | Sec 14.3 (Tests 9, 10, 11, 13) | Enforces strict relational binding on actual schema. |
| **6. Cryptographic Capability Token** | **ADDRESSED** | Sec 10.3.2 | HMAC-SHA256 signed payload with constant-time verification (`hmac.compare_digest`). | Sec 14.3 (Test 12) | Requires `SNAPSHOT_CAPABILITY_SECRET` management. |
| **7. Accurate Memory Complexity** | **ADDRESSED** | Sec 6.2 | Inner chunk slicing loop bounds provider buffer to $\le 64\text{ KB}$; total memory accounts for upstream packet. | Sec 14.2 (Test 7), Sec 14.3 (Test 14) | Upstream chunk memory depends on ASGI server/client buffer. |
| **8. Filesystem Path Security** | **ADDRESSED** | Sec 6.4 | Normalization + `os.lstat` component traversal without following symlinks; POSIX `O_NOFOLLOW`. | Sec 14.2 (Test 6) | Cannot protect against hostile local OS root process. |
| **9. Permanent Asset Immutability** | **ADDRESSED** | Sec 5.2 | Generic `delete()` removed; separate `quarantine_asset()` and restricted GC. | Sec 14.3 (Test 15) | Referenced assets are permanently undeletable. |
| **10. GLB Validator Edge Cases** | **ADDRESSED** | Sec 8.1, 8.2 | Subset strictly restricted to Chunk 0 JSON and Chunk 1 BIN; semantic version tuple comparison. | Sec 14.1 (Tests 6, 8) | Container check does not guarantee WebGL rendering. |
| **11. Commit Ambiguity Handling** | **ADDRESSED** | Sec 9.2, 9.3, ADR 5 | Banned deletion on ambiguous commit; fresh session verification; asset preservation. | Sec 14.3 (Test 16) | Preserves asset under doubt; reconciler resolves later. |
| **12. Multi-Worker Manifest Fencing** | **NEEDS DECISION** | Sec 18.1, 18.2 | Filesystem manifests provide local operational state for Topologies A & B; Topology C requires DB table migration. | Sec 14.3 (Test 1, 2) | Architecture decision documented in Section 18. |

---

## 18. Supported Deployment Topologies & Schema Assessment

### 18.1 Supported Deployment Topologies for Sprint 1B.2
1. **Topology A: Single-Process FastAPI Application (Supported Baseline for Sprint 1B.2):**
   - Single FastAPI process + PostgreSQL.
   - Storage resides on local NVMe/SSD.
   - Filesystem manifests + parent-room row locking provide authoritative race-free coordination.
2. **Topology B: Multi-Worker FastAPI Process on Shared Filesystem (Supported for Sprint 1B.2):**
   - Multiple Uvicorn worker processes on a single host or sharing an exclusive POSIX/NTFS volume.
   - Filesystem manifests provide local durable metadata. Authoritative serialization across workers is enforced by PostgreSQL parent-room row locking (`cinema_rooms.id FOR UPDATE`).
3. **Topology C: Distributed Multi-Instance Cluster without Shared Filesystem (Future Production Topology):**
   - Independent container nodes (e.g. Kubernetes pods) connecting to S3/Cloudflare R2 without a shared filesystem volume.
   - **Limitation:** Filesystem manifests (`storage/tmp/manifests/`) cannot be shared across nodes.
   - **Resolution:** Requires a centralized relational database table for ingestion manifests.

### 18.2 Future Migration Requirement for Distributed Topology C
When migrating from local/shared storage to distributed cloud containers (Topology C), a dedicated database migration will be required:
- **Migration Candidate:** `0004_create_asset_ingestion_manifests_table.py`
  - Columns:
    - `id UUID PRIMARY KEY DEFAULT gen_random_uuid()`
    - `room_id UUID NOT NULL REFERENCES cinema_rooms(id)`
    - `room_model_id UUID NOT NULL REFERENCES room_models(id)`
    - `staging_key VARCHAR(512) NOT NULL`
    - `permanent_key VARCHAR(512) NULL`
    - `state VARCHAR(32) NOT NULL DEFAULT 'RECEIVING'`
    - `fencing_token INTEGER NOT NULL DEFAULT 1`
    - `lease_expires_at TIMESTAMPTZ NOT NULL`
    - `worker_id VARCHAR(128) NULL`
    - `asset_sha256 VARCHAR(64) NOT NULL`
    - `file_size_bytes BIGINT NOT NULL`
    - `created_at TIMESTAMPTZ NOT NULL DEFAULT now()`
    - `updated_at TIMESTAMPTZ NOT NULL DEFAULT now()`
  - Indices & Constraints:
    - Index on `(state, lease_expires_at)` for fast reconciler scanning.
    - Check constraint on `state IN ('RECEIVING', 'STAGED', 'VALIDATED', 'PROMOTING', 'PROMOTED', 'DB_COMMITTED', 'CLEANED')`.
- **Sprint 1B.2 Scope Assessment:**
  For Sprint 1B.2's target scope (Topologies A and B using `LocalStorageProvider`), the combination of atomic filesystem manifests and PostgreSQL parent-room row locking is **completely sufficient without adding database tables or migrations in this sprint**.
