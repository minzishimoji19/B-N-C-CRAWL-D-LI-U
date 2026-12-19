# SPRINT 1B.2.1 — ARCHITECTURE REVISION REPORT (VERSION 1.5)

| Report Metadata | Details |
| :--- | :--- |
| **Document ID** | CGV-3D-SPRINT-1B-2-1-V1-5-REPORT |
| **Title** | Sprint 1B.2.1 Final Targeted Architecture Revision Report |
| **Target Document** | [`docs/SPRINT_1B_2_1_ASSET_STORAGE_DESIGN.md`](file:///c:/Users/anhsp/OneDrive/Desktop/ĐẶT%20VÉ%203D/cgv-mcp/docs/SPRINT_1B_2_1_ASSET_STORAGE_DESIGN.md) |
| **Revised Version** | **v1.5 — Final Targeted Architecture Correction** |
| **Status** | PENDING FINAL ARCHITECTURE REVIEW |
| **Author** | Senior Python Backend Architect |
| **Date** | 2026-11-23 |

---

## 1. Executive Summary

This report documents the architectural corrections implemented in version **v1.5** of the Asset Storage Architecture & Room Model Version Management Design (`docs/SPRINT_1B_2_1_ASSET_STORAGE_DESIGN.md`).

All changes were executed strictly under the **DOCUMENTATION-ONLY** constraint:
- **No Python source code files were modified.**
- **No ORM models were modified.**
- **No database tables or schema constraints were modified.**
- **No Alembic migrations were created or executed.**
- **Sprint 1B.2.2 implementation has NOT been started.**

---

## 2. Exact Sections Changed

| Section | Detailed Summary of Modifications |
| :--- | :--- |
| **Document Metadata & Revision History** | Updated version to `v1.5 — Final Targeted Architecture Correction`, status to `PENDING FINAL ARCHITECTURE REVIEW`, and recorded v1.5 changelog entry. |
| **Section 5: Storage Provider Abstraction** | Removed generic `delete()` method from `AssetStorageProvider`. Separated temporary staging cleanup (`discard_staged()`) from orphan movement (`quarantine_asset()`), reinforcing permanent asset immutability. |
| **Section 6.1: Directory Partitioning & Initialization** | Specified that `root_dir.resolve()` is executed strictly once during startup provider initialization, never synchronously inside request loops. |
| **Section 6.2: Complete Async I/O & Bounded Chunk Slicing** | Implemented inner chunk slicing loop strictly capping provider-owned buffers to 64 KB; provided honest memory complexity accounting distinguishing upstream chunks from provider heap; enforced exclusive staging file creation (`O_CREAT \| O_EXCL`). |
| **Section 6.3: Crash-Safe Promotion & Durability Analysis** | Specified exclusive creation (`O_CREAT \| O_EXCL`) for transient promotion files (`.promote_{uuid}.tmp`); clearly distinguished atomic visibility from filesystem crash durability (POSIX directory fsync vs Windows NTFS Change Journal). |
| **Section 6.4: Secure Path Inspection & Symlink Traversal Protection** | Reconciled prose and code to strictly use `os.lstat` component traversal without following symlinks; documented TOCTOU windows, POSIX leaf `O_NOFOLLOW` flag, Windows reparse points, and the local OS boundary limit. |
| **Section 7: Future Cloud Object Storage Integration** | Removed broad claims of automatic cloud compatibility; documented conditional write nuances (`If-None-Match: "*"`) and non-universality across legacy S3/MinIO appliances. |
| **Section 8.1 & 8.2: Binary GLB Validation Pipeline** | Restricted supported chunks strictly to Chunk 0 JSON and optional Chunk 1 BIN (rejecting extra vendor/extension chunks); specified semantic version tuple parsing for `asset.minVersion`. |
| **Section 8.3: Validator Guarantees Scope & Limits** | Removed claims that container checks prevent WebGL crashes; clearly articulated that Tier 1/2 checks do not guarantee glTF semantic validity or successful Three.js rendering. |
| **Section 9.4: Authoritative Concurrency & Manifest Coordination** | Distinguished atomic file replacement from concurrent update serialization; selected PostgreSQL parent-room row locking (`cinema_rooms.id`) as the authoritative coordinator; established canonical locking invariants; detailed atomic claim files and fail-closed preservation on DB disconnect. |
| **Section 10.3: Complete Historical Asset Authorization & Capability Tokens** | Required `context.publication_id IS NOT NULL`, `resolution_status == 'RESOLVED'`, exact room/version binding, and exclusive `effective_to` temporal validation; specified full HMAC-SHA256 capability token contract with constant-time verification. |
| **Section 11: Security Architecture & Threat Mitigation** | Updated threat matrix reflecting honest memory accounting, row-lock reconciliation, and capability token protection. |
| **Section 14: Testing & Quality Assurance Plan** | Updated with 16 failure, concurrency, and authorization test specifications; clearly calibrated test status distinguishing proposed specifications from existing passing baseline tests. |
| **Section 15: Architectural Decision Records** | Updated ADR 3 (Bounded Chunk Slicing) and ADR 6 (Authoritative Parent-Room Row-Lock Synchronization). |
| **Section 17: Architecture Review Checklist** | Calibrated review matrix with concrete design citations, explicit safety invariants, corresponding test specifications, and honest limitation/assumption tracking. |
| **Section 18: Supported Deployment Topologies & Schema Assessment** | Clarified supported topologies (Topology A: Single-Process, Topology B: Multi-Worker Shared Filesystem, Topology C: Distributed Multi-Instance Cloud); documented future migration candidate `0004_create_asset_ingestion_manifests_table.py`. |

---

## 3. Decisions Made for Unresolved Architectural Issues

### 3.1 Manifest Concurrency & Fencing Coordination
- **Issue:** `os.replace()` provides atomic visibility, but does not provide compare-and-swap (CAS) semantics across multiple concurrent workers. Process-local counters cannot guarantee global fencing across multi-worker Uvicorn processes.
- **Decision:** **PostgreSQL transaction row locking on `cinema_rooms.id` is selected as the authoritative coordinator.**
- **Rationale:** 
  - Version creation is inherently auditorium-scoped. `RoomService.create_model_version()` already acquires `SELECT id FROM cinema_rooms WHERE id = :room_id FOR UPDATE`.
  - By mandating that the background reconciler must acquire the exact same row lock before quarantining an asset, synchronization is authoritatively managed by PostgreSQL's ACID transaction manager.
  - Filesystem manifests are retained for durable local operational metadata (storing in-flight hashes and upload session IDs for restart recovery), but are explicitly **not** relied upon for distributed compare-and-swap update serialization.

### 3.2 Canonical Parent-Room Row-Lock Invariant
- **Issue:** Reconciler resolving `cinema_id` and `room_code` independently could race with room renames or concurrent uploaders targeting the same room.
- **Decision:** Standardized on a single canonical lock identity: **`cinema_rooms.id` (UUID)**.
- **Rules Established:**
  1. Uploader holds `SELECT id FROM cinema_rooms WHERE id = :room_id FOR UPDATE` continuously across promotion and DB commit/rollback.
  2. Reconciler resolves `cinema_rooms.id` under row lock and holds it while checking references and moving assets to quarantine.
  3. If PostgreSQL is unreachable, the reconciler **fails closed** and preserves all assets.

### 3.3 Historical Snapshot Authorization & Capability Tokens
- **Issue:** A UUID `snapshot_id` alone is a database primary key, not a client secret. Furthermore, previous query logic could evaluate to true when `publication_id` was NULL.
- **Decision:**
  - Query now strictly mandates: `context.resolution_status == 'RESOLVED'` AND `context.publication_id IS NOT NULL`.
  - Enforced exclusive upper boundary for publication validity: `publication.effective_to IS NULL OR snapshot.created_at < publication.effective_to`.
  - Specified a cryptographically signed **Capability Token contract** (HMAC-SHA256) binding `snapshot_id`, `room_id`, and `version_id` with constant-time verification (`hmac.compare_digest`).

### 3.4 Accurate Memory Accounting
- **Issue:** In v1.4, claiming total per-upload memory $\le 128\text{ KB}$ was false if the upstream ASGI server yielded an incoming chunk larger than 64 KB.
- **Decision:** Explicitly separated memory components:
  - Provider buffer is strictly capped at 64 KB via an inner chunk slicing loop.
  - Total process memory per upload is truthfully documented as $M_{\text{upstream}} + 128\text{ KB}$.

---

## 4. Database Schema Sufficiency Assessment

- **Current Status for Sprint 1B.2 Scope:**
  - The target deployment topology for Sprint 1B.2 is **Topology A (Single-Process FastAPI)** and **Topology B (Multi-Worker on Shared Filesystem Volume)**.
  - For Topologies A and B, the existing PostgreSQL schema (`0003_create_room_registry_tables`) is **100% sufficient**:
    - `room_model_versions` already includes all required metadata columns (`asset_uri`, `asset_file_size_bytes`, `asset_sha256`, `coordinate_system`, `geometry_metadata_json`).
    - `snapshot_room_contexts` already contains `source_snapshot_id`, `resolved_room_id`, `resolved_model_version_id`, and `publication_id`.
    - PostgreSQL row locking on `cinema_rooms.id` provides complete transactional serialization.
    - **No database migration is required for Sprint 1B.2.**
- **Future Migration for Distributed Cloud Clusters (Topology C):**
  - When scaling to independent container pods without a shared volume, filesystem manifests cannot be shared across nodes.
  - Section 18.2 documents a planned future migration: `0004_create_asset_ingestion_manifests_table.py` for distributed cloud orchestration.

---

## 5. Proven Guarantees vs Underlying Assumptions

| Guarantee Claimed | Status | Architectural Basis / Proof | Underlying Operational Assumptions |
| :--- | :---: | :--- | :--- |
| **No Committed Record References Missing Asset** | **PROVEN BY DESIGN** | PostgreSQL `cinema_rooms.id FOR UPDATE` row lock blocks reconciler until uploader transaction commits or rolls back. | Uploader and reconciler connect to the same PostgreSQL database cluster. |
| **No Partial File Visible to Readers** | **PROVEN BY DESIGN** | Transient promotion file is written on the same volume and moved via atomic no-overwrite `os.link` / `os.rename`. | Filesystem adheres to POSIX / NTFS directory entry link/rename atomicity. |
| **Provider Heap Memory Bound ($\le 128\text{ KB}$)** | **PROVEN BY DESIGN** | Inner slicing loop strictly segments incoming chunks to the remaining capacity of the 64 KB buffer. | Python runtime garbage collector promptly reclaims completed chunk slices. |
| **Total Memory Bound ($\le 192\text{ KB}$)** | **CONDITIONAL ASSUMPTION** | Bounded provider heap + upstream ASGI chunk. | **Assumption:** Upstream ASGI server / client buffer yields chunks $\le 64\text{ KB}$. If upstream yields 5 MB, process memory reflects it. |
| **Power-Loss Crash Durability** | **CONDITIONAL ASSUMPTION** | Pre-promotion `fsync` on file descriptor; parent directory `fsync` on POSIX. | **Assumption:** Hardware drive flushes write cache to non-volatile storage. On Windows, NTFS journaling semantics apply. |
| **Filesystem Path Traversal Protection** | **PROVEN FOR USER INPUT** | Strict forward-slash key validation + `os.lstat` component traversal without following symlinks. | **Assumption:** Local operating system permissions (`chmod 0700` / NTFS ACLs) prevent hostile local OS processes with root/admin rights from tampering with `STORAGE_LOCAL_ROOT`. |

---

## 6. Test Plan Calibration: Specifications vs Executed Tests

- **Executed Baseline Tests:** **110 passed, 2 skipped** (all existing unit, integration, and repository tests from Sprint 1A and Sprint 1B.1).
- **Specified Tests (Section 14.3):** 16 detailed concurrency, failure, and authorization test cases designed for implementation in Sprints 1B.2.2 through 1B.2.5.
- **Calibration Note:** The document explicitly clarifies that the 16 failure/concurrency scenarios are **test specifications**, not implemented or executed tests, preventing false representation of test coverage.

---

## 7. Architectural Integrity Confirmations

- **No source code was modified.**
- **No database tables or schemas were modified.**
- **No Alembic migrations were created or executed.**
- **Existing test suite remains passing:** **110 passed, 2 skipped, 0 failed**.
- **Implementation of Sprint 1B.2.2 has NOT been started.** The document is complete, internally consistent, and ready for final architecture review.
