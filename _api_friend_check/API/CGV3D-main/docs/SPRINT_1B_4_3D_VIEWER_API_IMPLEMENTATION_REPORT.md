# SPRINT 1B.4 — 3D VIEWER INTEGRATION CONTRACT & BACKEND READ API IMPLEMENTATION REPORT

**Project:** CGV 3D Booking Assistance Platform  
**Sprint:** 1B.4  
**Date:** 2026-11-23  
**Status:** COMPLETE & VERIFIED  
**Alembic Head:** `0006_add_resolution_provenance_to_snapshot_room_contexts` (no new migration required)  
**Regression Test Suite:** 252 passed, 2 skipped (opt-in live CGV), 0 failed

---

## 1. Executive Summary

Sprint 1B.4 delivers a versioned, frontend-independent 3D viewer contract (`docs/SPRINT_1B_4_3D_VIEWER_API_CONTRACT.md`) and a strictly read-only backend read API (`GET /api/v1/seatmap-snapshots/{snapshot_id}/viewer`) that supplies every piece of data needed by the upcoming React + Three.js / React Three Fiber 3D viewer and its 2D fallback renderer.

All room resolution, historical publication validation, asset integrity checks, capability-token issuance, and seat-to-anchor matching are owned exclusively by the backend using existing repositories, services, and database tables without adding any schema migration or duplicating existing subsystems.

---

## 2. Contract Design Summary

The formal API contract is documented in `docs/SPRINT_1B_4_3D_VIEWER_API_CONTRACT.md` (`schema_version = 1`):
- **Snapshot block:** Exact persisted source & pricing snapshot metadata (`snapshot_id`, `pricing_snapshot_id`, `cinema_id`, `session_id`, `show_date`, `captured_at`, `pricing_calculated_at`, `pricing_version`, `pricing_model`, `currency`, `seatmap_source_status`).
- **Sanitized Room Context block:** `resolution_status`, `resolved_room_id`, `room_display_name`, `room_label`, `screen_type`, and a sanitized `resolution_warning` code (never leaks admin notes or raw `metadata_json`).
- **Model block:** `model_available`, `room_model_id`, `model_version_id`, `publication_id`, `model_status`, `model_version_number`, capability-signed `asset_url`, `asset_token_expires_at`, `asset_sha256`, `asset_size_bytes`, `asset_format`.
- **Coordinate System block:** Canonical glTF 2.0 / Three.js right-handed `+Y` up, `-Z` forward, model-local meters, `UNIT_QUATERNION_XYZW` orientation, plus unmodified `stored_metadata` from `RoomModelVersion.coordinate_system`.
- **Fallback block:** Explicit `render_mode` (`3D`, `3D_PARTIAL`, `2D_FALLBACK`), `fallback_reason`, `mapping_completeness`, and seat counts.
- **Seats, Sweet Box Pairs, and 2D Rows:** All real CGV seats with pricing and validated 3D anchors, paired Sweet Box pricing/coverage descriptors, and the full 2D spatial row grid preserving layout placeholders.

---

## 3. Files Created and Modified

### Created Files
- `docs/SPRINT_1B_4_3D_VIEWER_API_CONTRACT.md` — Formal versioned 3D Viewer API contract.
- `src/app/schemas/viewer.py` — Versioned Pydantic DTOs and enums (`ViewerApiResponse`, `ViewerData`, `ViewerFallbackReason`, `ViewerRenderMode`, `SeatMappingCompleteness`, `ViewerSeatMappingStatus`, `Vec3Schema`, `QuaternionSchema`, etc.).
- `src/app/services/viewer_service.py` — Strictly read-only `ViewerService` orchestrating historical snapshot loading, publication authorization, storage integrity verification, capability URL minting, and batched seat-to-anchor mapping.
- `tests/test_api_v1_3d_viewer.py` — Unit and end-to-end PostgreSQL integration test suite for the 3D viewer API.
- `docs/SPRINT_1B_4_3D_VIEWER_API_IMPLEMENTATION_REPORT.md` — This implementation report.

### Modified Files
- `src/app/api/dependencies.py` — Added `get_viewer_service()` dependency provider.
- `src/app/api/routes/seatmap_snapshots.py` — Added `GET /api/v1/seatmap-snapshots/{snapshot_id}/viewer`.

---

## 4. Endpoint Specification & Example Response

- **Route:** `GET /api/v1/seatmap-snapshots/{snapshot_id}/viewer`
- **Status Codes:**
  - `200 OK` — Complete viewer descriptor (either `3D`, `3D_PARTIAL`, or `2D_FALLBACK`).
  - `404 Not Found` — `SNAPSHOT_NOT_FOUND` when `snapshot_id` does not exist.
  - `422 Unprocessable Content` — Invalid UUID format.
  - `500 Internal Server Error` — Unexpected database error.
- **Side Effects:** Strictly read-only. Zero CGV HTTP requests, zero DB writes, zero row locks.

```json
{
  "data": {
    "schema_version": 1,
    "snapshot": {
      "snapshot_id": "...",
      "pricing_snapshot_id": "...",
      "cinema_id": "006",
      "session_id": "3001",
      "show_date": "2026-11-23",
      "captured_at": "2026-11-23T12:00:00Z",
      "pricing_calculated_at": "2026-11-23T12:00:00Z",
      "pricing_version": 1,
      "pricing_model": "DELTA",
      "currency": "VND",
      "seatmap_source_status": "OK"
    },
    "room_context": {
      "resolution_status": "RESOLVED",
      "resolved_room_id": "...",
      "room_display_name": "Cinema 1",
      "room_label": "Cinema 1",
      "screen_type": "STANDARD",
      "resolution_warning": "SYSTEM_MIGRATED_UNVERIFIED_PROVENANCE"
    },
    "model": {
      "model_available": true,
      "room_model_id": "...",
      "model_version_id": "...",
      "publication_id": "...",
      "model_status": "VALIDATED",
      "model_version_number": 1,
      "asset_url": "/api/v1/assets/room-model-versions/<version_id>?token=<hmac-token>",
      "asset_token_expires_at": "2026-11-23T13:00:00Z",
      "asset_sha256": "...",
      "asset_size_bytes": 72,
      "asset_format": "GLB"
    },
    "fallback": {
      "render_mode": "3D",
      "fallback_reason": "NONE",
      "mapping_completeness": "COMPLETE",
      "total_real_seats": 4,
      "mapped_seat_count": 4,
      "unmapped_seat_count": 0
    }
  },
  "meta": { "request_id": "..." }
}
```

---

## 5. Snapshot Consistency Guarantees

- Loads the exact `CGVSourceSnapshot` by `snapshot_id` and its paired `PricingSnapshot` via `SnapshotRepository`.
- Never substitutes the latest snapshot for a showtime.
- Never mixes seat layout from one snapshot with pricing from another.
- Never re-runs `CGVRoomResolutionService` or reads current `cgv_room_mappings` for historical snapshots.
- Never substitutes the room's current publication when a newer version is published later.

---

## 6. Historical Publication Authorization Behavior

When `context.resolution_status == RESOLVED`, `ViewerService` validates:
1. Room exists and belongs to `source_snapshot.cinema_id`.
2. Both `context.publication_id` and `context.resolved_model_version_id` are non-null (otherwise `MODEL_NOT_PUBLISHED`).
3. Referenced publication and model version records exist (`MODEL_NOT_FOUND` if absent).
4. Model version status is `VALIDATED` or `DEPRECATED` (`MODEL_NOT_VALIDATED` if `DRAFT`/`REJECTED`).
5. Ownership and temporal validity: `context.resolved_room_id == version.room_id`, `publication.room_id == version.room_id`, `publication.model_version_id == version.id`, `context.created_at is not None` (fail closed), and `publication.effective_from <= context.created_at < publication.effective_to` (zero tolerance; otherwise `PUBLICATION_NOT_EFFECTIVE`).
6. Physical storage existence, byte size, and SHA-256 checksum match (`ASSET_UNAVAILABLE` if missing/corrupted).

---

## 7. Asset Capability-Token Behavior & Lifetime

- Reuses `app.assets.delivery.issue_historical_snapshot_asset_token()` directly (zero duplicate token systems).
- Mints an HMAC-SHA256 token bound to `(snapshot_id, room_id, version_id, publication_id, asset_sha256)` with TTL `Settings.ASSET_CAPABILITY_TTL_SECONDS` (default `3600` seconds).
- Returns relative API delivery path `/api/v1/assets/room-model-versions/{version_id}?token={token}` plus `asset_token_expires_at`.
- Never logs capability tokens, never leaks filesystem paths, and degrades gracefully to `ASSET_UNAVAILABLE` if `ASSET_CAPABILITY_SECRET` is unconfigured or storage verification fails.

---

## 8. Seat Identity & Anchor Matching Algorithm

1. Iterates strictly over `pricing_snapshot.pricing_result.seats` (real seats only — layout placeholders are never emitted in `seats` or matched to anchors).
2. Matches strictly by `seat.area_code == mapping.cgv_areacode` within `version.id` (never by row-local `Seat.id` alone).
3. Verifies `mapping.model_version_id == version.id`, `anchor.model_version_id == version.id`, `anchor.is_active is True`, and prevents duplicate anchor assignment via `used_anchor_ids`.
4. Unmapped seats preserve full CGV identity, status, and pricing with `mapping_status = "UNMAPPED"` and `anchor_id = position = rotation = null`.

---

## 9. Sweet Box Handling

- `sweet_box_pairs` preserves exact pair pricing (`original_pair_price`, `pair_delta`, `selling_pair_price`, `currency`, `couple_code`, `seat_ids`) from `PricingSnapshot` without recalculation.
- Enriches each pair with `mapped_seat_count` and `all_seats_mapped` so the frontend accurately reflects complete vs. partial 3D mapping of paired seats.

---

## 10. Partial Mapping & Fallback Behavior

- **Complete 3D (`3D` / `NONE` / `COMPLETE`):** Model authorized and all real seats mapped to valid anchors.
- **Partial 3D (`3D_PARTIAL` / `SEAT_MAPPING_INCOMPLETE` / `PARTIAL` or `EMPTY`):** Model authorized and delivered, mapped seats include 3D transforms, unmapped seats remain selectable in 2D fallback (`rows` grid included).
- **2D Fallback (`2D_FALLBACK`):** Returned with explicit `fallback_reason` (`ROOM_UNRESOLVED`, `ROOM_AMBIGUOUS`, `ROOM_CONFLICT`, `MODEL_NOT_PUBLISHED`, `MODEL_NOT_FOUND`, `MODEL_NOT_VALIDATED`, `PUBLICATION_NOT_EFFECTIVE`, `ASSET_UNAVAILABLE`) while preserving full CGV seatmap and pricing.

---

## 11. Query Efficiency & N+1 Prevention

- All database reads are **O(1) constant queries** per request regardless of seat count:
  - Source snapshot (1), pricing snapshot (1), room context (1), cinema room (1), publication (1), model version (1), capability token join (1), batched active anchors `list_by_model_version` (1), batched seat mappings `list_by_model_version` (1).
- Zero per-seat database queries; in-memory `dict` lookups join seats, mappings, and anchors in $O(N)$ time.

---

## 12. Test Coverage & Exact Pytest Results

### Full Suite Execution (`uv run pytest`)
- **Total Collected:** 254
- **Passed:** 252
- **Skipped:** 2 (opt-in live CGV network tests in `tests/test_cgv_integration.py` and `tests/test_multi_cinema_verification.py`)
- **Failed:** 0
- **Duration:** 32.38s

### Sprint 1B.4 New Tests (`tests/test_api_v1_3d_viewer.py`)
- **Unit Test (1 passed):**
  - `test_viewer_service_missing_context_timestamp_fails_closed` — verifies missing `context.created_at` fails closed to `PUBLICATION_NOT_EFFECTIVE` without exposing `asset_url`.
- **PostgreSQL End-to-End Integration Test (1 passed):**
  - `test_3d_viewer_api_full_contract_fallbacks_and_historical_consistency` — verifies 404 unknown snapshot, complete 3D viewer response, end-to-end capability URL GLB download (`200 OK` exact binary match + `401` on tampered token), repeated row-local `Seat.id` disambiguation via `area_code`, placeholder exclusion from `seats` & inclusion in `rows`, Sweet Box pair semantics, partial mapping (`3D_PARTIAL`), historical `v1` retention after `v2` publication, `MODEL_NOT_PUBLISHED` even after late publication, `CONFLICT` & `UNRESOLVED` fallbacks, corrupted checksum `ASSET_UNAVAILABLE` fallback, no leaked admin notes or storage paths, and zero CGV network calls.
- **Live CGV Tests Executed:** 0 (opt-in skips preserved).

---

## 13. Alembic Head & Database State

- **Verified via `uv run alembic current`:** `0006_add_resolution_provenance_to_snapshot_room_contexts (head)`
- No new Alembic migration was needed or created.

---

## 14. Known Limitations & Deferred Work

1. **Frontend 3D Renderer:** React + Three.js / React Three Fiber viewer implementation is deferred to the frontend sprint.
2. **Blender Asset Production:** Physical auditorium GLB modeling and seat-anchor authoring pipelines are out of scope for Sprint 1B.4.
3. **Customer Booking Request Submission:** Order-assistance request submission workflow is deferred to a subsequent sprint.

---

## 15. Safety & Compliance Confirmation

- **Database Safety:** No destructive database operations were performed. PostgreSQL was never reset, dropped, or recreated. No historical migrations were altered.
- **CGV Read-Only Safety:** No CGV booking/order-creation methods (`add_tickets`, `book_order_by_compound`) were invoked or modified. No live CGV calls were performed.
