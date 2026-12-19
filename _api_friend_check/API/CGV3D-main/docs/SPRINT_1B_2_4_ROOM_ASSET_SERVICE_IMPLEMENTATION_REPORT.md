# SPRINT 1B.2.4 — ROOM ASSET SERVICE & RECONCILIATION IMPLEMENTATION REPORT

| Report Metadata | Details |
| :--- | :--- |
| **Document ID** | CGV-3D-SPRINT-1B-2-4-REPORT |
| **Title** | Sprint 1B.2.4 RoomAssetService & Reconciliation Implementation Report |
| **Sprint** | Sprint 1B.2.4 |
| **Status** | COMPLETED — READY FOR ARCHITECTURE REVIEW |
| **Architecture Reference** | [`docs/SPRINT_1B_2_1_ASSET_STORAGE_DESIGN.md`](file:///c:/Users/anhsp/OneDrive/Desktop/ĐẶT%20VÉ%203D/cgv-mcp/docs/SPRINT_1B_2_1_ASSET_STORAGE_DESIGN.md) (v1.5) |
| **Alembic Revision** | `0003_create_room_registry_tables` (Unchanged) |
| **Date** | 2026-11-23 |

---

## 1. Files Created and Modified

### Created Files
- [`src/app/assets/__init__.py`](file:///c:/Users/anhsp/OneDrive/Desktop/ĐẶT%20VÉ%203D/cgv-mcp/src/app/assets/__init__.py) — Public exports for the room asset orchestration subsystem.
- [`src/app/assets/exceptions.py`](file:///c:/Users/anhsp/OneDrive/Desktop/ĐẶT%20VÉ%203D/cgv-mcp/src/app/assets/exceptions.py) — Domain exceptions (`RoomAssetError`, `AssetValidationFailedError`, `AssetPromotionError`, `AssetCommitAmbiguousError`, `AssetReconciliationError`).
- [`src/app/assets/schemas.py`](file:///c:/Users/anhsp/OneDrive/Desktop/ĐẶT%20VÉ%203D/cgv-mcp/src/app/assets/schemas.py) — Typed immutable results (`AssetUploadResult`, `AssetMetadataInspection`, `ReconciliationAction`, `ReconciliationItem`, `ReconciliationReport`).
- [`src/app/assets/service.py`](file:///c:/Users/anhsp/OneDrive/Desktop/ĐẶT%20VÉ%203D/cgv-mcp/src/app/assets/service.py) — `RoomAssetService` coordinating staging, GLB validation, room-locked promotion, commit-ambiguity recovery, inspection, and reconciliation.
- [`tests/test_room_asset_service.py`](file:///c:/Users/anhsp/OneDrive/Desktop/ĐẶT%20VÉ%203D/cgv-mcp/tests/test_room_asset_service.py) — 12 PostgreSQL integration, failure-handling, and multi-session concurrency tests.
- [`docs/SPRINT_1B_2_4_ROOM_ASSET_SERVICE_IMPLEMENTATION_REPORT.md`](file:///c:/Users/anhsp/OneDrive/Desktop/ĐẶT%20VÉ%203D/cgv-mcp/docs/SPRINT_1B_2_4_ROOM_ASSET_SERVICE_IMPLEMENTATION_REPORT.md) — This report.

### Modified Files (Narrow Storage Interface Addition)
- [`src/app/storage/base.py`](file:///c:/Users/anhsp/OneDrive/Desktop/ĐẶT%20VÉ%203D/cgv-mcp/src/app/storage/base.py) — Added `list_keys(scope: AssetScope)` to `AssetStorageProvider` so reconciliation never bypasses the storage abstraction to touch filesystem paths directly.
- [`src/app/storage/local.py`](file:///c:/Users/anhsp/OneDrive/Desktop/ĐẶT%20VÉ%203D/cgv-mcp/src/app/storage/local.py) — Implemented non-blocking `list_keys()` via `anyio.to_thread.run_sync` with symlink/junction filtering.

---

## 2. Transaction Boundaries and Lock Order

### Upload Lifecycle (`upload_room_model_asset`)
1. **Pass 1 (Outside DB Transaction):** Stream incoming bytes through `storage.stage_stream()` with SHA-256 hashing and size budgeting.
2. **Pass 2 (Outside DB Transaction):** Validate staged asset via `GLBValidator.validate_stored_asset()`. Invalid assets are immediately discarded via `storage.discard_staged()` and raise `AssetValidationFailedError`.
3. **Phase 3 (Explicit DB Transaction):**
   - Look up `RoomModel` by `room_model_id`.
   - Acquire authoritative pessimistic row lock on canonical parent `cinema_rooms.id` (`RoomRepository.lock_for_update()`).
   - Allocate next sequential `version_number` (`RoomModelRepository.get_next_version_number()`).
   - Derive server-side immutable `PermanentKey` (`models/{cinema_id}/{room_code}/v{version_number}/model.glb`).
   - Promote staged asset via `storage.promote()` while holding the room row lock.
   - Insert `DRAFT` `RoomModelVersion` via non-committing `RoomModelRepository.create_version()`.
   - Commit transaction, then perform best-effort `storage.discard_staged()`.

### Reconciliation (`reconcile_room_assets`)
1. Scans staged keys (`list_keys(AssetScope.STAGED)`) and discards expired staging files older than `staging_ttl_seconds`.
2. Groups permanent keys (`list_keys(AssetScope.PERMANENT)`) by `(cinema_id, room_code)`.
3. For each room group, opens a DB transaction, resolves the room, acquires the exact same canonical parent row lock (`RoomRepository.lock_for_update(session, room.id)`), collects all referenced `asset_uri`s across `room_model_versions`, `room_model_publications`, and `snapshot_room_contexts`, and quarantines unreferenced permanent files past `permanent_orphan_grace_seconds` **while holding the lock**.
4. Performs DB-to-storage integrity audit detecting missing assets or SHA-256/size mismatches.

---

## 3. Failure Recovery Behavior

- **Validation failure:** Staging file discarded immediately; no permanent key created; no DB row written.
- **Promotion failure:** DB transaction rolls back; staging file discarded; raises `AssetPromotionError` or `AssetAlreadyExistsError`.
- **Confirmed pre-commit DB error (e.g., `IntegrityError`):** DB rolls back; newly promoted unreferenced file is safely moved to quarantine (`confirmed_pre_commit_rollback`); staging file discarded.
- **Ambiguous DB commit error (e.g., `OperationalError` on `commit()`):** Permanent asset is **never deleted or quarantined**. If `verify_session_factory` is provided, a fresh session verifies whether the version committed and recovers cleanly; otherwise preserves the asset on disk and raises `AssetCommitAmbiguousError`.
- **Post-commit staging cleanup failure:** Logged and returned as a warning (`staging_cleaned=False`) without failing the committed upload.
- **DB unavailable during reconciliation:** Fails closed (`SKIPPED_DB_UNAVAILABLE`) and preserves all permanent assets.

---

## 4. Test Execution & Exact Results

### New RoomAssetService Tests
- **Command:** `uv run pytest tests/test_room_asset_service.py -v`
- **Result:** **12 passed, 0 failed** in 7.54s.

### Full Regression Suite
- **Command:** `uv run pytest -m "not live"`
- **Result:** **171 passed, 2 skipped, 0 failed** (159 existing tests + 12 new RoomAssetService PostgreSQL tests; 2 live-CGV opt-in tests skipped).

---

## 5. Coverage Matrix (Implemented vs Tested vs Planned)

| Capability | Status | Evidence |
| :--- | :--- | :--- |
| Stage -> Validate -> Lock -> Promote -> Persist | **Implemented & Tested** | `test_upload_lifecycle_stage_validate_promote_persist` |
| Invalid GLB rejection & staging cleanup | **Implemented & Tested** | `test_invalid_glb_rejected_and_staging_cleaned` |
| Missing `RoomModel` staging cleanup | **Implemented & Tested** | `test_missing_room_model_cleans_staging` |
| Promotion failure rollback & cleanup | **Implemented & Tested** | `test_storage_promotion_failure_rolls_back_and_cleans_staging` |
| Confirmed pre-commit DB error quarantine | **Implemented & Tested** | `test_confirmed_pre_commit_db_failure_quarantines_promoted_asset` |
| Ambiguous commit preservation & fresh-session recovery | **Implemented & Tested** | `test_ambiguous_commit_preserves_asset_and_recovers_when_committed` |
| Staging cleanup failure tolerance after commit | **Implemented & Tested** | `test_staging_cleanup_failure_does_not_fail_committed_upload` |
| Orphan quarantine, grace period, missing asset detection, idempotency | **Implemented & Tested** | `test_reconciliation_orphans_grace_period_missing_assets_and_idempotency` |
| Fail-closed reconciliation when DB unavailable | **Implemented & Tested** | `test_reconciliation_fails_closed_when_db_unavailable` |
| Two concurrent uploads serialized by PG room row lock | **Implemented & Tested** | `test_concurrent_uploads_serialized_by_postgres_room_lock` |
| Upload racing with reconciler on independent PG sessions | **Implemented & Tested** | `test_upload_racing_with_reconciler_preserves_committed_asset` |
| Two concurrent reconcilers on same orphan | **Implemented & Tested** | `test_two_concurrent_reconcilers_on_same_orphan_are_idempotent` |
| DB-to-storage hash/size mismatch detection | **Implemented; not separately integration-tested in this file** | Implemented in `inspect_version_asset` and `reconcile_room_assets` Step 3 |
| Quarantine sidecar repair / incomplete sidecar recovery | **Planned (deferred)** | Current `LocalStorageProvider` writes sidecar atomically via `.tmp` + `os.replace` |
| HTTP upload/delivery routes & capability tokens | **Planned (Sprint 1B.2.5)** | Out of scope for Sprint 1B.2.4 |
| Distributed DB manifest table (`0004`) | **Planned (future cloud cluster topology)** | Not required for Sprint 1B.2 single/shared-volume deployment |

---

## 6. Known Limitations & Validator Scope Note

- **GLB Validator Strict Subset:** `GLBValidator` intentionally rejects unknown/vendor chunks beyond Chunk 0 (JSON) and optional Chunk 1 (BIN), and validates `buffers[0].byteLength` against the GLB BIN chunk rather than performing full Khronos semantic/accessor/WebGL validation.
- **Deployment Topology:** Reconciliation via `LocalStorageProvider.list_keys()` + PostgreSQL `cinema_rooms.id` row locks supports single-process and multi-worker shared-filesystem deployments. Multi-node cloud deployments without a shared filesystem will require the future S3 provider and DB manifest table.

---

## 7. Database Schema Confirmation

- **No ORM models were modified.**
- **No database schemas or tables were modified.**
- **No Alembic migrations were created or executed** (head remains `0003_create_room_registry_tables`).
