# SPRINT 1B.1.3: REPOSITORY & SERVICE LAYER REPORT

**Module:** Room Registry Repositories, Business Services, Immutability, Publication & Snapshot Integration  
**Date:** 2026-11-23  
**Status:** Complete  
**Final Verdict:** **ACCEPTED**  

---

## 1. Executive Summary

- **Implementation Status:** Complete. Implemented the full asynchronous Repository Layer (6 repositories), Domain Exception Hierarchy, Frozen Domain Models, `RoomService`, `PublicationService`, `RoomResolutionService`, and backward-compatible `SnapshotService` integration.
- **Overall Result:** All 91 automated tests pass (including PostgreSQL TOCTOU immutability, concurrent publication locking, historical snapshot consistency, and CGV GET isolation). 2 opt-in live CGV smoke tests remain skipped.
- **Blocking Limitations:** None.

---

## 2. Pre-Implementation Findings

- **Existing Code Inspected:**
  - ORM models in [src/app/db/models/room.py](file:///C:/Users/anhsp/OneDrive/Desktop/ĐẶT%20VÉ%203D/cgv-mcp/src/app/db/models/room.py) and [src/app/db/models/\_\_init\_\_.py](file:///C:/Users/anhsp/OneDrive/Desktop/ĐẶT%20VÉ%203D/cgv-mcp/src/app/db/models/__init__.py).
  - Snapshot services & repositories in [src/app/services/snapshots/](file:///C:/Users/anhsp/OneDrive/Desktop/ĐẶT%20VÉ%203D/cgv-mcp/src/app/services/snapshots/).
  - Pricing repository in [src/app/services/pricing/repository.py](file:///C:/Users/anhsp/OneDrive/Desktop/ĐẶT%20VÉ%203D/cgv-mcp/src/app/services/pricing/repository.py) (`SELECT ... FOR UPDATE` conventions).
  - Dependency injection in [src/app/api/dependencies.py](file:///C:/Users/anhsp/OneDrive/Desktop/ĐẶT%20VÉ%203D/cgv-mcp/src/app/api/dependencies.py).
- **Architecture Decisions Applied:**
  - Repositories accept `session: AsyncSession`, execute queries/flushes, and **never** commit transactions.
  - Services own transaction boundaries via `_atomic_transaction(session)` (joining outer transactions via `begin_nested()` SAVEPOINTs or starting `begin()`).
  - Domain models returned by repositories and services are frozen Pydantic models (`ConfigDict(frozen=True)`) using `FrozenJsonDict` for immutable JSON fields.
- **Data-Source Limitations Discovered:**
  - Raw CGV seatmap responses do not contain `session.room`. Existing `SnapshotService.fetch_and_create_snapshot` takes `(cinema_id, session_id, show_date)`. To avoid introducing hidden CGV schedule calls and maintain 100% backward compatibility, an optional `cgv_room_label: str | None = None` parameter was added. When omitted, `SnapshotRoomContext` records `UNRESOLVED` honestly without fabricating room associations.

---

## 3. Files Created

### Domain Exceptions & Models
- [src/app/exceptions/room_exceptions.py](file:///C:/Users/anhsp/OneDrive/Desktop/ĐẶT%20VÉ%203D/cgv-mcp/src/app/exceptions/room_exceptions.py) & [\_\_init\_\_.py](file:///C:/Users/anhsp/OneDrive/Desktop/ĐẶT%20VÉ%203D/cgv-mcp/src/app/exceptions/__init__.py): Clean domain exception hierarchy (`RoomNotFoundError`, `VersionImmutableError`, `PublicationNotEligibleError`, `PublicationConflictError`, etc.).
- [src/app/services/rooms/models.py](file:///C:/Users/anhsp/OneDrive/Desktop/ĐẶT%20VÉ%203D/cgv-mcp/src/app/services/rooms/models.py): Frozen Pydantic domain models and enums (`CinemaRoom`, `RoomModel`, `RoomModelVersion`, `RoomSeatAnchor`, `RoomSeatMapping`, `RoomModelPublication`, `SnapshotRoomContext`, `RoomResolutionResult`, `FrozenJsonDict`).

### Repository Layer (`src/app/repositories/`)
- [room_repository.py](file:///C:/Users/anhsp/OneDrive/Desktop/ĐẶT%20VÉ%203D/cgv-mcp/src/app/repositories/room_repository.py): `RoomRepository` (`CinemaRoomRecord` CRUD, existence check, `lock_for_update`).
- [room_model_repository.py](file:///C:/Users/anhsp/OneDrive/Desktop/ĐẶT%20VÉ%203D/cgv-mcp/src/app/repositories/room_model_repository.py): `RoomModelRepository` (`RoomModelRecord` & `RoomModelVersionRecord` queries, `lock_version_for_update`).
- [seat_anchor_repository.py](file:///C:/Users/anhsp/OneDrive/Desktop/ĐẶT%20VÉ%203D/cgv-mcp/src/app/repositories/seat_anchor_repository.py): `SeatAnchorRepository` (`RoomSeatAnchorRecord` CRUD).
- [seat_mapping_repository.py](file:///C:/Users/anhsp/OneDrive/Desktop/ĐẶT%20VÉ%203D/cgv-mcp/src/app/repositories/seat_mapping_repository.py): `SeatMappingRepository` (`RoomSeatMappingRecord` CRUD and `areacode` lookup).
- [publication_repository.py](file:///C:/Users/anhsp/OneDrive/Desktop/ĐẶT%20VÉ%203D/cgv-mcp/src/app/repositories/publication_repository.py): `PublicationRepository` (create, get current, list history, expire current).
- [snapshot_room_context_repository.py](file:///C:/Users/anhsp/OneDrive/Desktop/ĐẶT%20VÉ%203D/cgv-mcp/src/app/repositories/snapshot_room_context_repository.py): `SnapshotRoomContextRepository` (create, get by `source_snapshot_id` or `id`, list by room).
- [\_\_init\_\_.py](file:///C:/Users/anhsp/OneDrive/Desktop/ĐẶT%20VÉ%203D/cgv-mcp/src/app/repositories/__init__.py): Repository exports.

### Service Layer (`src/app/services/`)
- [room_service.py](file:///C:/Users/anhsp/OneDrive/Desktop/ĐẶT%20VÉ%203D/cgv-mcp/src/app/services/room_service.py): `RoomService` managing rooms, models, lifecycle transitions, and TOCTOU-safe immutability enforcement.
- [publication_service.py](file:///C:/Users/anhsp/OneDrive/Desktop/ĐẶT%20VÉ%203D/cgv-mcp/src/app/services/publication_service.py): `PublicationService` governing atomic publication replacement, eligibility, and history.
- [room_resolution_service.py](file:///C:/Users/anhsp/OneDrive/Desktop/ĐẶT%20VÉ%203D/cgv-mcp/src/app/services/room_resolution_service.py): `RoomResolutionService` for deterministic label normalization, DB-only resolution, and historical snapshot context retrieval.

### Tests
- [tests/test_room_services.py](file:///C:/Users/anhsp/OneDrive/Desktop/ĐẶT%20VÉ%203D/cgv-mcp/tests/test_room_services.py): Unit tests and full PostgreSQL integration suite covering immutability, TOCTOU locking, concurrent publication, and snapshot integration.

---

## 4. Files Modified

1. **[src/app/services/snapshots/models.py](file:///C:/Users/anhsp/OneDrive/Desktop/ĐẶT%20VÉ%203D/cgv-mcp/src/app/services/snapshots/models.py):** Added optional `room_context: SnapshotRoomContext | None = None` to `SnapshotBundle` with consistency validation.
2. **[src/app/services/snapshots/service.py](file:///C:/Users/anhsp/OneDrive/Desktop/ĐẶT%20VÉ%203D/cgv-mcp/src/app/services/snapshots/service.py):** Integrated optional `RoomResolutionService` and optional `cgv_room_label` into `fetch_and_create_snapshot`, and read-only historical `room_context` loading into `get_snapshot`, `get_pricing_snapshot`, `refresh_pricing`, and `get_latest_snapshot_for_showtime`.
3. **[src/app/api/dependencies.py](file:///C:/Users/anhsp/OneDrive/Desktop/ĐẶT%20VÉ%203D/cgv-mcp/src/app/api/dependencies.py):** Added `get_room_service`, `get_publication_service`, `get_room_resolution_service` providers and injected `RoomResolutionService` into `get_snapshot_service`.

---

## 5. Repository Implementation

Each repository strictly isolates SQLAlchemy 2.x async persistence without business rules or hidden commits:
- **`RoomRepository`:** `create_room`, `get_by_id`, `get_by_cinema_and_room_code`, `list_by_cinema`, `exists`, `update_room`, `lock_for_update`.
- **`RoomModelRepository`:** `create_model`, `get_model_by_id`, `get_model_by_room_id`, `create_version`, `get_version_by_id`, `list_versions_by_model`, `get_latest_version_by_model`, `get_next_version_number`, `lock_version_for_update`, `update_draft_version`, `update_version_status`.
- **`SeatAnchorRepository`:** `create_anchor`, `get_by_id`, `list_by_model_version`, `update_anchor`, `delete_anchor`.
- **`SeatMappingRepository`:** `create_mapping`, `get_by_id`, `get_by_version_and_areacode`, `list_by_model_version`, `update_mapping`, `delete_mapping`.
- **`PublicationRepository`:** `create_publication`, `get_by_id`, `get_current_for_room`, `list_history_for_room`, `expire_current_for_room`.
- **`SnapshotRoomContextRepository`:** `create_context`, `get_by_source_snapshot_id`, `get_by_id`, `list_by_resolved_room`.

---

## 6. Service Implementation

- **`RoomService`:** Enforces room/model creation, sequential version numbering under room lock, quaternion unit-length validation, lifecycle transitions (`DRAFT -> VALIDATED -> DEPRECATED`, `DRAFT -> REJECTED`), and strict immutability of non-DRAFT versions.
- **`PublicationService`:** Enforces `VALIDATED` eligibility and room ownership, atomically expires previous current publication and inserts new publication, and preserves full historical audit trail.
- **`RoomResolutionService`:** Normalizes CGV room labels (trim, collapse whitespace, Unicode `.casefold()`), enforces 0-match $\to$ `UNRESOLVED` and $>1$-match $\to$ `AMBIGUOUS` (never guesses), and loads historical snapshots by persisted `resolved_model_version_id` and `publication_id`.

---

## 7. Immutability and Concurrency

- **Parent-Version Locking (TOCTOU Prevention):** Every mutation on `RoomModelVersion` (`update_draft_version`, `validate_model_version`, `reject_model_version`, `deprecate_model_version`) or its dependent `RoomSeatAnchor` / `RoomSeatMapping` acquires `SELECT ... FOR UPDATE` on `room_model_versions` before inspecting `status == DRAFT`. Concurrent validation and anchor mutation serialize cleanly without producing invalid states.
- **Lock Ordering:** Services consistently acquire locks top-down (`cinema_rooms` $\to$ `room_model_versions`) to prevent deadlocks.
- **Publication Locking & Partial Unique Index:** `PublicationService.publish_version` locks `cinema_rooms` first, then `room_model_versions`, expires the prior active row, and inserts the new active row. PostgreSQL's `ix_room_model_publications_single_current` provides the final database-level guard; any `IntegrityError` triggers rollback of the savepoint/transaction and raises `PublicationConflictError` without corrupting prior state.

---

## 8. Snapshot Integration

- **Creation (`fetch_and_create_snapshot`):** Accepts optional `cgv_room_label`. Inside the same atomic DB transaction as source and pricing snapshots, `RoomResolutionService.create_snapshot_room_context` resolves the room (or marks `UNRESOLVED`/`AMBIGUOUS`) and records the exact `resolved_room_id`, `resolved_model_version_id`, and `publication_id` current at creation time.
- **Retrieval (`get_snapshot`, `get_pricing_snapshot`, `get_latest_snapshot_for_showtime`):** Reads persisted `SnapshotRoomContext` purely from PostgreSQL. **Zero CGV network calls are made.** Subsequent model publications never alter historical snapshot resolutions.
- **Limitation:** Callers that omit `cgv_room_label` (such as existing Sprint 1A endpoints) receive `UNRESOLVED` context and continue using 2D fallback until an upstream showtime resolver supplies `session.room`.

---

## 9. Database and Migration Impact

- **Migration Needed?** **No.** The Sprint 1B.1.2 schema (`0003_create_room_registry_tables`) already satisfies all requirements.
- **Schema Preservation:** All Sprint 1A and Sprint 1B.1.2 constraints and historical migrations remain completely untouched.
- **Alembic Status:** `0003_create_room_registry_tables (head)`.

---

## 10. Test Results

- **Service, Concurrency & Integration Tests (`uv run pytest tests/test_room_services.py -v`):** **2 passed** (including real PostgreSQL TOCTOU `gather`, concurrent publication `gather`, historical version retention, and CGV spy isolation).
- **Full Regression Suite (`uv run pytest -v`):** **91 passed, 2 skipped, 0 failed** in 6.22s.
  - Skipped: `test_opt_in_live_cgv_read_only_catalog_smoke`, `test_live_multi_cinema_smoke` (opt-in live CGV network tests).
- **Live CGV Verification:** Not performed (no live CGV requests made during this sprint).

---

## 11. Acceptance Checklist

- [x] Repository layer implemented — **PASS**
- [x] RoomService implemented — **PASS**
- [x] RoomResolutionService implemented — **PASS**
- [x] PublicationService implemented — **PASS**
- [x] Model-version immutability enforced — **PASS**
- [x] TOCTOU race conditions addressed through transaction locking — **PASS**
- [x] Anchor and mapping writes restricted by parent version lifecycle — **PASS**
- [x] Publication eligibility enforced — **PASS**
- [x] Publication changes are atomic — **PASS**
- [x] Concurrent publication behavior verified against PostgreSQL — **PASS**
- [x] Historical publication records preserved — **PASS**
- [x] SnapshotRoomContext populated where reliable context exists — **PASS**
- [x] Unresolved and ambiguous room states represented explicitly — **PASS**
- [x] Exact historical model version/publication references persisted — **PASS**
- [x] Old snapshots never silently switch to a newer model — **PASS**
- [x] Snapshot GET operations never call CGV — **PASS**
- [x] Existing SnapshotService behavior remains compatible — **PASS**
- [x] Existing database constraints remain intact — **PASS**
- [x] New automated tests pass — **PASS**
- [x] Full regression suite passes (excluding documented opt-in tests) — **PASS**
- [x] No unrelated features or scope creep introduced — **PASS**

---

## 12. Known Limitations

1. Existing `POST /api/v1/seatmap-snapshots` endpoint does not yet pass `cgv_room_label` to `SnapshotService.fetch_and_create_snapshot`; snapshots created via that unextended endpoint store `UNRESOLVED` until API integration is implemented in a subsequent sprint.

---

## 13. Final Verdict

**ACCEPTED**

All repository, service, immutability, concurrency, and snapshot integration requirements have been implemented and verified with real PostgreSQL integration tests and a clean 91/91 non-live regression suite.
