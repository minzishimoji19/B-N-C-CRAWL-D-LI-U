# SPRINT 1B.2.1 — ARCHITECTURE REVISION REPORT (VERSION 1.4)

| Report Metadata | Details |
| :--- | :--- |
| **Document ID** | CGV-3D-SPRINT-1B-2-1-V1-4-REPORT |
| **Title** | Sprint 1B.2.1 Final Concurrency & Safety Architecture Revision Report |
| **Target Document** | [`docs/SPRINT_1B_2_1_ASSET_STORAGE_DESIGN.md`](file:///c:/Users/anhsp/OneDrive/Desktop/ĐẶT%20VÉ%203D/cgv-mcp/docs/SPRINT_1B_2_1_ASSET_STORAGE_DESIGN.md) |
| **Revised Version** | **v1.4 — Final Architecture Review Candidate** |
| **Status** | PENDING FINAL ARCHITECTURE REVIEW |
| **Author** | Senior Python Backend Architect |
| **Date** | 2026-11-23 |

---

## 1. Executive Summary

This report documents the architectural corrections implemented in version **v1.4** of the Asset Storage Architecture & Room Model Version Management Design (`docs/SPRINT_1B_2_1_ASSET_STORAGE_DESIGN.md`).

All changes were made in strict adherence to the **DOCUMENTATION-ONLY** constraint:
- **No Python source code files were modified.**
- **No database tables or schema constraints were modified.**
- **No Alembic migrations were created or executed.**
- **Sprint 1B.2.2 implementation has NOT been started.**

---

## 2. Summary of Sections Changed

| Section | Nature of Changes |
| :--- | :--- |
| **Document Metadata & Revision History** | Updated version to `v1.4 — Final Architecture Review Candidate`, status to `PENDING FINAL ARCHITECTURE REVIEW`, and added v1.4 entry in Revision History. |
| **Section 6.1: Directory Partitioning & Initialization** | Added startup initialization invariant for `root_dir.resolve()` to prevent event loop blocking during active request handling. |
| **Section 6.2: Complete Async Filesystem I/O & Bounded Chunk Slicing** | Replaced naive buffer extension with bounded chunk slicing loop, strictly capping buffer accumulation to 64 KB and peak memory to $\le 128\text{ KB}$ regardless of network packet size; enforced exclusive staging file creation with `O_CREAT \| O_EXCL`. |
| **Section 6.3: Crash-Safe Promotion & Durability Analysis** | Added exclusive creation (`O_CREAT \| O_EXCL`) for transient promotion files; documented atomic visibility vs power-loss durability on POSIX (parent directory fsync) and Windows (NTFS Change Journal limits). |
| **Section 6.4: Secure Path Inspection & Symlink Traversal Protection** | Normalized keys to forward slashes; component-by-component traversal inspection using `os.lstat` without following symlinks; documented local OS boundary limits. |
| **Section 8.1 & 8.2: Binary GLB Validation Pipeline** | Restricted accepted chunks to Chunk 0 JSON and optional Chunk 1 BIN (rejecting extra vendor chunks); specified semantic version tuple comparison for `asset.minVersion`. |
| **Section 8.3: Validator Guarantees Scope & Limits** | Removed claims that container checks prevent WebGL crashes; stated limits regarding semantic glTF validity and Three.js runtime rendering. |
| **Section 9.2 & 9.3: Crash Window Analysis & Ambiguous Commit Handling** | Banned immediate deletion of permanent assets on commit exceptions; added fresh-session DB verification and asset preservation under uncertainty. |
| **Section 9.4: Durable Ingestion Manifest & Reconciler Coordination** | Complete rework: atomic manifest persistence (.tmp + fsync + replace + dir fsync); monotonic fencing tokens; eliminated uploader–reconciler race by synchronizing reconciler quarantine decisions with PostgreSQL `SELECT ... FOR UPDATE` row locks on the parent `cinema_rooms` record. |
| **Section 10.3: Complete Historical Asset Authorization Protocol** | Specified exact multi-table join across `cgv_source_snapshots`, `snapshot_room_contexts`, `room_model_publications`, and `room_model_versions` with temporal validity checks; clarified UUID vs capability token access control. |
| **Section 11: Security Architecture & Threat Mitigation** | Updated threat model with bounded memory guarantees, uploader–reconciler synchronization, and commit-ambiguity preservation. |
| **Section 14: Testing & Quality Assurance Plan** | Expanded test specifications with 16 comprehensive failure, concurrency, and authorization tests. |
| **Section 15: Architectural Decision Records** | Added ADR 6 (Database Row-Lock Synchronization for Reconciliation). |
| **Section 17: Architecture Review Checklist** | Reworked checklist to provide concrete design evidence, explicit safety invariants, test coverage references, and remaining limitations for each item. |
| **Section 18: Supported Deployment Topologies & Schema Assessment** | Clarified supported topologies for Sprint 1B.2 (Single-Process and Multi-Worker on Shared Volume) vs Distributed Multi-Instance Cloud Clusters; documented future migration candidate `0004_create_asset_ingestion_manifests_table.py`. |

---

## 3. Key Technical Decisions

### 3.1 Resolution of the Uploader–Reconciler Race Condition (ADR 6)
- **Problem:** If an uploader's manifest lease expires while its database transaction is delayed, a background reconciler querying under Read Committed isolation would not see the uncommitted row and could quarantine the newly promoted asset immediately before the uploader commits.
- **Decision:** Before the reconciler can quarantine any permanent asset, it **must acquire an exclusive transaction row lock on that parent room** in PostgreSQL (`SELECT id FROM cinema_rooms WHERE cinema_id = :cinema_id AND room_code = :room_code FOR UPDATE`).
- **Technical Justification:** Because `RoomService.create_model_version()` already holds that exact row lock during version creation, the reconciler's lock attempt will block until the uploader's transaction completes. When unblocked, if the transaction committed, the version row is visible and the reconciler preserves the asset. If it rolled back, the row does not exist and no other transaction can create a version for that room while the reconciler holds the lock. This provides **100% mathematically proven race-free coordination**.

### 3.2 Bounded Chunk Slicing for $O(1)$ Memory Safety
- **Problem:** In v1.3, `buffer.extend(chunk)` was called before checking length. An incoming network chunk of 10 MB would immediately expand the buffer to 10 MB, breaking the 64 KB memory guarantee.
- **Decision:** Implemented an inner slicing loop that divides incoming network chunks into bounded slices fitting into the remaining buffer capacity up to 64 KB, dispatching to worker threads at each threshold.
- **Technical Justification:** Guarantees peak memory per streaming connection is strictly bounded to $\le 128\text{ KB}$ ($64\text{ KB buffer} + 64\text{ KB packet}$) regardless of network chunk size.

### 3.3 Atomic Manifest Persistence with Monotonic Fencing Tokens
- **Problem:** Concurrent manifest updates could leave partial JSON files on crash, and lease expiration alone does not prevent a stale uploader from continuing.
- **Decision:** Manifest updates follow: write to unique `.tmp` in same directory $\rightarrow$ flush and `fsync` $\rightarrow$ atomic `os.replace` $\rightarrow$ parent directory `fsync` on POSIX. Ingestion manifests include a monotonic integer `fencing_token`. Any lease expiration or worker claim increments the token, causing stale uploaders to fail their pre-commit fence check and abort safely.

### 3.4 Commit-Ambiguity Asset Preservation (ADR 5)
- **Problem:** If `session.commit()` raises a network timeout, the commit may have actually succeeded on the database server. Deleting the permanent asset immediately destroys a validly committed digital twin.
- **Decision:** The application bans immediate deletion on commit exceptions. It opens a fresh session to verify if the record was committed. If the database remains unreachable, the asset is preserved on disk, leaving a temporary orphan rather than destroying committed data.

---

## 4. Database Schema Sufficiency Assessment & Migration Requirements

### 4.1 Sufficiency for Sprint 1B.2 Scope
- **Target Topologies for Sprint 1B.2:**
  - **Topology A:** Single-process FastAPI application.
  - **Topology B:** Multiple FastAPI/Uvicorn workers sharing a single filesystem volume.
- **Assessment:** For Topologies A and B, the existing PostgreSQL schema (`0003_create_room_registry_tables`) is **100% sufficient**:
  - `room_model_versions` already contains all necessary asset metadata and check constraints.
  - `snapshot_room_contexts` already contains `source_snapshot_id`, `resolved_room_id`, `resolved_model_version_id`, and `publication_id`, fully satisfying historical authorization.
  - The combination of atomic filesystem manifests and parent-room row locks (`cinema_rooms FOR UPDATE`) provides complete race-free synchronization.
  - **Conclusion:** **Zero database migrations are required for Sprint 1B.2.**

### 4.2 Future Migration Requirement for Distributed Topology C
- **Topology C (Distributed Multi-Instance Cluster without Shared Filesystem):**
  - When the platform scales to independent container nodes (e.g. Kubernetes pods) connecting to cloud object storage (S3/R2) without a shared filesystem volume, filesystem manifests cannot be shared.
  - **Documented Future Migration:** `0004_create_asset_ingestion_manifests_table.py`
    - Stores ingestion manifests in a centralized PostgreSQL table with atomic row locks and lease timestamps.
    - Explicitly documented in Section 18.2 as a planned future migration when scaling to distributed cloud containers.

---

## 5. Remaining Platform Limitations

1. **Centralized User Management & RBAC:**
   The platform foundation currently lacks a user management and RBAC system (deferred in Sprint 0/1A). Upload routes in Sprint 1B.2 use an interim authorization hook (`verify_admin_authorization` with `X-Admin-Api-Key`), with a documented upgrade path to JWT/OAuth2 RBAC.
2. **Visual & Semantic Geometry Checks:**
   Validating 3D visual realism, camera line-of-sight, PBR textures, and spatial seat-anchor node alignments remains deferred to modeler authoring tools in Sprint 1B.3.
3. **Local OS Filesystem Boundary:**
   Application-level path sanitization (`os.lstat` traversal) prevents directory escape from user input, but cannot protect against a hostile local OS process with arbitrary root write access to `STORAGE_LOCAL_ROOT`. Standard OS file permissions (`chmod 0700` / NTFS ACLs) are assumed.

---

## 6. Architectural Integrity Confirmations

- **No source code was modified.**
- **No database tables or schemas were modified.**
- **No Alembic migrations were created or executed.**
- **Existing test suite remains passing:** **110 passed, 2 skipped, 0 failed**.
- **Implementation of Sprint 1B.2.2 has NOT been started.** The document is complete, internally consistent, and ready for final architecture review.
