# SPRINT 1B.3.4 — ADMIN ROOM MAPPING API & HISTORICAL RESOLUTION PROVENANCE REPORT

**Project:** CGV 3D Booking Assistance Platform  
**Sprint:** 1B.3.4  
**Date:** 2026-11-23  
**Status:** COMPLETE & VERIFIED  
**Alembic Head:** `0006_add_resolution_provenance_to_snapshot_room_contexts`  
**Regression Test Suite:** 250 passed, 2 skipped (live CGV opt-in), 0 failed

---

## 1. Executive Summary & Implementation Status

Sprint 1B.3.4 delivers two foundational capabilities completing the CGV Physical Room Resolution & Mapping subsystem (Sprint 1B.3):

1. **Historical Resolution Provenance (`metadata_json` on `snapshot_room_contexts`):**
   - Added Alembic migration `0006_add_resolution_provenance_to_snapshot_room_contexts` introducing `metadata_json JSONB NOT NULL DEFAULT '{}'::jsonb` on `snapshot_room_contexts`.
   - Every newly persisted snapshot room context now stores a deterministic, versioned JSONB provenance payload capturing `normalized_key`, `matched_mapping_id`, `mapping_type`, `match_method`, `confidence_score`, `candidate_room_ids`, `warnings`, and `reason`.
   - Preserves the permanent historical distinction between `SYSTEM_MIGRATED`, `EXACT_AUTO`, `ALIAS`, and `MANUAL_VERIFIED` even if upstream mappings are later verified, updated, or deprecated.
   - Unified publication transitions (`PublicationService`) and snapshot room context binding (`SnapshotRoomContextRepository`) onto a single authoritative PostgreSQL server clock (`SELECT clock_timestamp()`) and enforced fail-closed missing-timestamp rejection in both `issue_historical_snapshot_asset_token()` and `authorize_asset_delivery()`.

2. **Protected Administrative Room Mapping APIs:**
   - Implemented `RoomMappingService`, Pydantic request/response schemas, and 5 protected FastAPI routes under `/api/v1/admin/` using the existing constant-time `X-Admin-Api-Key` guard (`verify_admin_api_key`).
   - Enforces cinema isolation, active target room verification, Unicode label normalization reuse (`normalize_cgv_room_label()`), explicit verification semantics, conflict resolution audit trails, strict lifecycle transitions, parent-first row locking, and zero mutation of historical snapshot contexts.

---

## 2. Files Created and Modified

### Created Files
- `alembic/versions/0006_add_resolution_provenance_to_snapshot_room_contexts.py` — Additive Alembic migration adding `metadata_json` to `snapshot_room_contexts`.
- `src/app/db/clock.py` — Authoritative PostgreSQL `clock_timestamp()` UTC helper.
- `src/app/schemas/room_mappings.py` — Pydantic request/response DTOs and `ConflictResolutionAction` enum for Admin Room Mapping APIs.
- `src/app/services/room_mapping_service.py` — Administrative room mapping domain service with strict lock ordering, uniqueness enforcement, and audit trails.
- `src/app/api/routes/room_mappings.py` — Protected FastAPI routes for listing, creating, verifying, conflict-resolving, and transitioning CGV room mappings.
- `tests/test_provenance_and_timestamps.py` — Unit and PostgreSQL integration tests for migration `0006`, all provenance outcomes, rollback atomicity, fail-closed missing timestamps, and PostgreSQL clock authority.
- `tests/test_api_v1_admin_room_mappings.py` — End-to-end PostgreSQL API, authentication, cinema isolation, conflict resolution, concurrency, and historical snapshot immutability tests.
- `docs/SPRINT_1B_3_4_ADMIN_ROOM_MAPPING_API_REPORT.md` — This implementation report.

### Modified Files
- `src/app/db/models/room.py` — Added `metadata_json: Mapped[dict[str, Any]]` to `SnapshotRoomContextRecord`.
- `src/app/services/rooms/models.py` — Added `metadata: FrozenJsonDict` to `SnapshotRoomContext`.
- `src/app/repositories/snapshot_room_context_repository.py` — Added `metadata` and `created_at` parameters to `create_context()`, defaulting `created_at` to PostgreSQL `get_db_clock_timestamp(session)`, and mapping `metadata_json` in `_to_domain()`.
- `src/app/services/room_resolution_service.py` — Added `PROVENANCE_SCHEMA_VERSION = 1` and `build_resolution_provenance_metadata()`, persisting full resolution provenance inside `persist_snapshot_room_context()`.
- `src/app/services/publication_service.py` — Updated `publish_version()` and `unpublish_room()` to obtain publication transition timestamps from `get_db_clock_timestamp(session)` after acquiring the parent room lock.
- `src/app/assets/delivery.py` — Hardened both `issue_historical_snapshot_asset_token()` and `authorize_asset_delivery()` to use `context.created_at` exclusively, failing closed if `context.created_at is None` (zero fallback to `snapshot.created_at`, zero tolerance).
- `src/app/exceptions/room_exceptions.py` — Added `RoomMappingNotFoundError`, `RoomMappingConflictError`, `RoomMappingValidationError`, and `InvalidRoomMappingTransitionError`.
- `src/app/repositories/room_mapping_repository.py` — Extended `list_by_cinema()` with `mapping_type` and safe escaped `raw_label_search` filters; added `lock_for_update()`; extended `update_status()` to support `room_id` and `mapping_type` updates.
- `src/app/api/dependencies.py` — Added `get_room_mapping_service()` dependency provider.
- `src/app/api/router.py` — Registered `room_mappings_router` on API v1 router.
- `src/app/api/errors.py` — Registered safe HTTP exception handlers for room mapping 404, 409, and 422 domain errors.

---

## 3. Migration Details & Current Alembic Head

- **Revision ID:** `0006_add_resolution_provenance_to_snapshot_room_contexts`
- **Down Revision:** `0005_allow_conflict_snapshot_room_status`
- **Current Alembic Head (verified via `uv run alembic current`):** `0006_add_resolution_provenance_to_snapshot_room_contexts (head)`

### DDL Applied
- **Upgrade:** `ALTER TABLE snapshot_room_contexts ADD COLUMN metadata_json JSONB NOT NULL DEFAULT '{}'::jsonb`
- **Downgrade:** `ALTER TABLE snapshot_room_contexts DROP COLUMN metadata_json`

### Safety Properties Verified
- Zero historical migrations modified.
- All existing `snapshot_room_contexts` rows automatically receive `{}` without rewriting historical resolution status or foreign key bindings.
- Full `0005 -> 0006 -> 0005 -> 0006` upgrade/downgrade cycle verified in an isolated PostgreSQL schema with zero data loss.

---

## 4. Provenance JSON Structure & Examples

Every new `snapshot_room_contexts` row written by `RoomResolutionService.persist_snapshot_room_context()` stores a deterministic versioned JSONB document (`schema_version = 1`).

### Example A: `SYSTEM_MIGRATED` Resolution
```json
{
  "schema_version": 1,
  "resolution": {
    "normalized_key": "room-num-2",
    "matched_mapping_id": "8e3b9f12-4c1b-4c5a-9b30-2a1d84e901ab",
    "mapping_type": "SYSTEM_MIGRATED",
    "match_method": "EXACT_RAW",
    "confidence_score": 0.75,
    "candidate_room_ids": [],
    "warnings": [
      "SYSTEM_MIGRATED_UNVERIFIED_PROVENANCE"
    ],
    "reason": "Exact raw label matched an ACTIVE SYSTEM_MIGRATED mapping; provenance remains unverified."
  }
}
```

### Example B: `CONFLICT` Outcome with Candidates
```json
{
  "schema_version": 1,
  "resolution": {
    "normalized_key": "room-num-5",
    "matched_mapping_id": "4c2d110e-9a40-41fb-8200-1e4a92c0a123",
    "mapping_type": "EXACT_AUTO",
    "match_method": "NONE",
    "confidence_score": 0.0,
    "candidate_room_ids": [
      "a9d5c03f-6e21-46e4-b78c-5f0d92e80001"
    ],
    "warnings": [
      "CONFLICTING_MAPPING"
    ],
    "reason": "Conflicting mapping(s) detected (1) for room label in cinema '006'; manual resolution required."
  }
}
```

### Legacy Records
Pre-0006 historical rows retain `{}` and are never silently upgraded or misrepresented as manually verified.

---

## 5. Timestamp Authority & Clock-Source Decision

### Authoritative Clock: PostgreSQL `clock_timestamp()`
Both `PublicationService` (`publish_version()`, `unpublish_room()`) and `SnapshotRoomContextRepository` (`create_context()`) now query `SELECT clock_timestamp()` via `src/app/db/clock.py` **after** acquiring their respective parent room row locks (`FOR UPDATE` vs `FOR SHARE`).

- **Why `clock_timestamp()` instead of `now()` / `CURRENT_TIMESTAMP`?**
  PostgreSQL `now()` returns transaction start time, which would cause a snapshot transaction that started earlier and waited on `FOR SHARE` to receive a timestamp earlier than a concurrently committed publication's `effective_from`. `clock_timestamp()` returns the live PostgreSQL server wall-clock time at statement execution, guaranteeing strict monotonicity across lock-serialized transactions and eliminating multi-node Python clock skew.
- **Strict Fail-Closed Validation in `src/app/assets/delivery.py`:**
  - Both `issue_historical_snapshot_asset_token()` and `authorize_asset_delivery()` validate strictly against `context.created_at`.
  - If `context.created_at is None`, authorization fails closed with `AssetDeliveryForbiddenError` (no fallback to `snapshot.created_at`).
  - Strict half-open interval semantics `[effective_from, effective_to)` are enforced with zero arbitrary tolerance.

---

## 6. Admin API Endpoint Specifications

All endpoints are mounted under `/api/v1` and protected by `X-Admin-Api-Key`.

| Method | Path | Status | Description |
| :--- | :--- | :--- | :--- |
| `GET` | `/api/v1/admin/cinemas/{cinema_id}/room-mappings` | `200` | List cinema-scoped mappings. Supports `status`, `mapping_type`, and case-insensitive `search` query filters. |
| `POST` | `/api/v1/admin/cinemas/{cinema_id}/room-mappings` | `201` | Create manual mapping. Creates unverified `ALIAS` by default; creates `MANUAL_VERIFIED` only when `verify=true` and `verified_by` is supplied. |
| `POST` | `/api/v1/admin/room-mappings/{mapping_id}/verify` | `200` | Explicitly verify an `ACTIVE` mapping. Records `verified_by`, `verified_at`, and appends audit trail preserving `original_mapping_type`. |
| `POST` | `/api/v1/admin/room-mappings/{mapping_id}/resolve-conflict` | `200` | Resolve a `CONFLICT` mapping via explicit decision (`SELECT_ROOM` with `target_room_id`, `DEPRECATE`, or `SUSPEND`) with audit trail. |
| `POST` | `/api/v1/admin/room-mappings/{mapping_id}/status` | `200` | Transition status (`SUSPENDED`, `DEPRECATED`, or safe reactivation of `SUSPENDED` -> `ACTIVE`). |

---

## 7. Authentication & Authorization Behavior

- Reuses the existing `verify_admin_api_key` dependency (`src/app/api/dependencies.py`) applied at the router level for all 5 endpoints.
- Uses `hmac.compare_digest()` against `Settings.ADMIN_API_KEY`.
- Missing or invalid `X-Admin-Api-Key` returns HTTP `401 Unauthorized` (`ADMIN_UNAUTHORIZED`).
- Unconfigured `ADMIN_API_KEY` fails closed with HTTP `503 Service Unavailable` (`ADMIN_AUTH_NOT_CONFIGURED`).
- No public mutation endpoints exist; no secrets are hardcoded or logged.

---

## 8. Domain Validation & Concurrency Handling

- **Cinema Isolation & Room Eligibility:** Target rooms must exist (`404`), belong to the requested cinema (`422`), and have `is_active=True` (`422`).
- **Label Normalization:** Reuses `normalize_cgv_room_label()`. Blank or unnormalizable labels are rejected (`422`). Original raw labels are preserved verbatim.
- **Explicit Verification Guard:** Creating a mapping without `verify=True` produces an unverified `ALIAS` (`verified_by=None`, `verified_at=None`), never `MANUAL_VERIFIED`.
- **Lifecycle Transition Table:**
  - `ACTIVE` -> `SUSPENDED`, `DEPRECATED`
  - `SUSPENDED` -> `ACTIVE` (only if room is active and no conflicting `ACTIVE` mapping exists), `DEPRECATED`
  - `CONFLICT` -> `SUSPENDED`, `DEPRECATED` (activation requires `/resolve-conflict`)
  - `DEPRECATED` -> terminal (reactivation rejected with `409`)
- **Lock Order & Concurrency:**
  - All mutations lock parent `cinema_rooms` row(s) with `SELECT ... FOR UPDATE` in deterministic UUID order first, then lock `cgv_room_mappings` with `SELECT ... FOR UPDATE`.
  - PostgreSQL partial unique index `uq_cgv_room_mappings_active_label` acts as the final atomic guard; `IntegrityError` is translated cleanly to `RoomMappingConflictError` (HTTP `409`).
  - No database locks are ever held during CGV HTTP calls.

---

## 9. Test Coverage & Exact Pytest Results

### Full Suite Execution (`uv run pytest`)
- **Total Collected:** 252
- **Passed:** 250
- **Skipped:** 2 (opt-in live CGV network tests: `tests/test_cgv_integration.py` and `tests/test_multi_cinema_verification.py`, skipped by default when live CGV env flags are unset)
- **Failed:** 0
- **Duration:** 25.51s

### Sprint 1B.3.4 Test Breakdown (5 new test functions added)
- **Unit Tests (2 passed):**
  - `tests/test_provenance_and_timestamps.py::test_provenance_serialization_missing_optional_values`
  - `tests/test_provenance_and_timestamps.py::test_missing_context_created_at_fails_closed_no_snapshot_fallback`
- **PostgreSQL Integration & Concurrency Tests (3 passed):**
  - `tests/test_provenance_and_timestamps.py::test_migration_0006_upgrade_downgrade_and_legacy_preservation`
  - `tests/test_provenance_and_timestamps.py::test_provenance_persistence_all_outcomes_rollback_and_clock_authority`
  - `tests/test_api_v1_admin_room_mappings.py::test_admin_room_mapping_api_full_lifecycle_and_concurrency`
- **Live CGV Tests Executed:** 0 (preserved opt-in skips).

---

## 10. Backward-Compatibility Assessment

- **Database Schema:** Strictly additive (`metadata_json` column with `DEFAULT '{}'::jsonb`). Existing rows, foreign keys, check constraints, and indexes are untouched.
- **Existing APIs:** Public catalog, showtime, snapshot, and asset delivery endpoints maintain identical contracts.
- **Historical Snapshots:** All existing historical snapshots remain readable, and subsequent mapping updates never alter historical `snapshot_room_contexts` rows or their persisted provenance.

---

## 11. Known Limitations & Deferred Work

1. **Snapshot GET API Serialization of Room Context/Provenance:** `SeatMapSnapshotData` does not yet expose `room_context` or `metadata_json` provenance fields publicly; exposing a sanitized 3D room/asset descriptor on snapshot read APIs is deferred to the upcoming 3D viewer integration sprint.
2. **Legacy Pre-0006 Rows:** Historical snapshots persisted prior to migration `0006` contain `{}` in `metadata_json`; by design, provenance is not retroactively fabricated from mutable current mappings.
3. **3D Rendering & Blender Production:** Explicitly out of scope for Sprint 1B.3.4.

---

## 12. Safety & Compliance Confirmation

- **Database Safety:** No destructive database operations were performed. PostgreSQL was never reset, dropped, or recreated. Migration `0006` was applied additively; historical migrations `0001`–`0005` were not modified.
- **CGV Read-Only Safety:** No CGV booking or order-creation methods (`add_tickets`, `book_order_by_compound`) were invoked or modified. No live CGV network operations were performed.
