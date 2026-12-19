# SPRINT 1B.3.3 — SNAPSHOT SERVICE SCHEDULE BRIDGING & ROOM RESOLUTION INTEGRATION REPORT

**Version:** 1.0  
**Status:** Completed & Verified  
**Date:** 2026-11-23  
**Alembic Head:** `0005_allow_conflict_snapshot_room_status`  
**Focused Test Suite:** 16 passed, 0 skipped, 0 failed (2.16s)  
**Full Regression Suite:** 245 collected — 243 passed, 2 skipped, 0 failed (19.44s)  

---

## 1. Sprint Summary and Final Verdict

**Verdict: PASS — Ready for Architecture Review.**

Sprint 1B.3.3 integrates authoritative server-side CGV schedule room extraction (`CGVScheduleBridge` with bounded in-memory LRU TTL caching) and conservative physical room resolution (`CGVRoomResolutionService`) into `SnapshotService` and FastAPI dependency injection.

All acceptance criteria are verified:
- Authoritative room labels are extracted strictly from the matching CGV schedule session (`session.room`).
- Client-supplied `cgv_room_label` values are strictly non-authoritative diagnostic hints and can never override or bypass the server-derived label.
- Schedule caching is bounded (LRU, default 128 entries), TTL-scoped (default 5 minutes), configurable, and disableable without external infrastructure.
- External CGV HTTP calls (schedule + seatmap) execute strictly **outside** database transactions and locks.
- Source snapshot, pricing snapshot, and historical room context persist atomically inside a single transaction.
- `GET` snapshot endpoints and `refresh_pricing()` perform zero CGV network calls and preserve historical model/publication bindings immutably.

---

## 2. Files Created

| File | Description |
| :--- | :--- |
| `src/app/services/rooms/schedule_bridge.py` | `CGVScheduleBridge`, `CinemaScheduleCache` (bounded LRU + TTL with injectable clock), `ScheduleRoomLookupResult`, `ScheduleRoomLookupStatus`, `CachedCinemaSchedule`, `ScheduleSessionRoomInfo`, and CGV date helpers (`parse_show_date`, `to_cgv_schedule_date`, `to_cgv_seatmap_date`). |
| `alembic/versions/0005_allow_conflict_snapshot_room_status.py` | Minimal, backward-compatible migration extending `ck_snapshot_room_contexts_status` to allow `'CONFLICT'`. |
| `tests/test_schedule_bridge_and_cache.py` | 14 unit tests covering schedule extraction, exact session matching, cinema isolation, error handling, date formatting, and deterministic LRU/TTL cache behavior (Cases 1–15). |
| `tests/test_snapshot_schedule_integration.py` | PostgreSQL integration and wire-format tests covering snapshot schedule bridging, anti-spoofing, graceful degradation, `AMBIGUOUS`/`CONFLICT`/`SYSTEM_MIGRATED`, no-model resolution, historical publication immutability, atomic rollback, zero-CGV GET/refresh, `YYYYMMDD` seatmap wire date, and network-outside-transaction verification (Cases 16–31). |
| `docs/SPRINT_1B_3_3_SCHEDULE_BRIDGING_IMPLEMENTATION_REPORT.md` | This implementation report. |

---

## 3. Files Modified

| File | Description |
| :--- | :--- |
| `src/app/core/config.py` | Added `CGV_SCHEDULE_CACHE_ENABLED` (`True`), `CGV_SCHEDULE_CACHE_TTL_SECONDS` (`300`), and `CGV_SCHEDULE_CACHE_MAX_ENTRIES` (`128`) with positive-integer validation. |
| `src/app/services/rooms/models.py` | Added `CONFLICT = "CONFLICT"` to `RoomResolutionStatus`. |
| `src/app/db/models/room.py` | Updated `ck_snapshot_room_contexts_status` on `SnapshotRoomContextRecord` to include `'CONFLICT'`. |
| `src/app/integrations/cgv/adapter.py` | Normalized ISO `YYYY-MM-DD` dates to `YYYYMMDD` in `CGVAdapter.get_seatmap` wire payload (preserving `YYYYMMDD` inputs untouched). |
| `src/app/services/room_resolution_service.py` | Added `persist_snapshot_room_context()` accepting `CGVRoomResolutionResult` and persisting historical room/model/publication bindings (supporting `CONFLICT` and resolved-without-publication). |
| `src/app/services/snapshots/models.py` | Added optional `room_resolution: CGVRoomResolutionResult | None = None` to `SnapshotBundle`. |
| `src/app/services/snapshots/service.py` | Integrated `CGVScheduleBridge` and `CGVRoomResolutionService` into `SnapshotService.fetch_and_create_snapshot` with strict network-outside-transaction boundaries and client-hint diagnostics. |
| `src/app/schemas/seatmap_snapshots.py` | Added optional non-authoritative `cgv_room_label: str | None` field to `CreateSeatMapSnapshotRequest`. |
| `src/app/api/routes/seatmap_snapshots.py` | Forwarded optional `cgv_room_label` to `SnapshotService.fetch_and_create_snapshot` when supplied. |
| `src/app/api/dependencies.py` | Wired `get_cgv_schedule_cache`, `get_cgv_schedule_bridge`, `get_cgv_room_resolution_service`, and injected them into `get_snapshot_service`. |

---

## 4. Schedule Response Structure Discovered

Inspected `src/cgv_mcp/models.py`, `src/app/integrations/cgv/adapter.py`, `src/app/integrations/cgv/normalizer.py`, and existing fixtures:
- Endpoint: `GET /cinemas/catalog_mobile/siteschedules/id/{cinema_id}/date/{DDMMYYYY}` (`CGVAdapter.get_cinema_schedules`).
- Hierarchy: `CinemaScheduleResponse.data` (`list[CinemaSchedule]`) → `movies` (`list[Movie]`) → `languages` (`list[Language]`) → `sessions` (`list[Session]`).
- Authoritative room field: `Session.room: str` (e.g., `"Cinema 3"`, `"Cinema 1 IMAX"`).
- Stable session identifier: `Session.id: int` (compared as stripped string).
- Cinema ownership field: `Session.cinema_id: str`.

---

## 5. Schedule Bridge Design

`CGVScheduleBridge.lookup_session_room(cinema_id, session_id, show_date)` executes:
1. Parses `show_date` into `(iso_date, DDMMYYYY)`.
2. Checks `CinemaScheduleCache` by `(cinema_id, iso_date)`.
3. On cache miss, calls `CGVAdapter.get_cinema_schedules(cinema_id, date=DDMMYYYY)`.
4. Defensively extracts immutable `ScheduleSessionRoomInfo` records into `CachedCinemaSchedule`. Malformed or failed responses are **never cached**.
5. Matches strictly by exact `session_id` and verifies `cinema_id` isolation.
6. Returns an immutable `ScheduleRoomLookupResult` (`FOUND`, `SESSION_NOT_FOUND`, `MISSING_ROOM_LABEL`, `CINEMA_MISMATCH`, `SCHEDULE_FETCH_FAILED`, `MALFORMED_SCHEDULE`, or `INVALID_DATE`).

---

## 6. Cache Implementation and Configuration

- **Class:** `CinemaScheduleCache` (`src/app/services/rooms/schedule_bridge.py`).
- **Data Structure:** `collections.OrderedDict[tuple[str, str], _CacheEntry]` providing O(1) deterministic LRU eviction.
- **Cache Key:** `(cinema_id, iso_show_date)`.
- **Settings (`src/app/core/config.py`):**
  - `CGV_SCHEDULE_CACHE_ENABLED = True`
  - `CGV_SCHEDULE_CACHE_TTL_SECONDS = 300` (5 minutes)
  - `CGV_SCHEDULE_CACHE_MAX_ENTRIES = 128`
- **Clock Injection:** Accepts `clock: Callable[[], float] = time.monotonic` for deterministic TTL unit testing without real-time sleeps.
- **Scope:** Caches immutable schedule session summaries only. Seatmaps are **never** cached.

---

## 7. Session Matching Rules

- Matches strictly on `str(session.id).strip() == str(session_id).strip()`.
- Enforces cinema isolation: if `session.cinema_id` is present and differs from requested `cinema_id`, returns `CINEMA_MISMATCH`.
- Rejects duplicate sessions with conflicting room labels (`MALFORMED_SCHEDULE`).
- Rejects blank/whitespace room labels (`MISSING_ROOM_LABEL`).
- Never selects the first session, never matches by movie title or start time, and never guesses from seat counts.

---

## 8. Date Conversion Behavior

- **Schedule API:** `to_cgv_schedule_date("2026-11-23")` → `"23112026"` (`DDMMYYYY`). Verified via mock assertion in `test_bridge_extracts_room_label_and_matches_exact_session_id`.
- **Seatmap API:** `CGVAdapter.get_seatmap` converts ISO `"2026-11-23"` to `"20261123"` (`YYYYMMDD`) on the HTTP wire payload while preserving `"20261123"` inputs unchanged. Verified via `httpx.MockTransport` in `test_seatmap_adapter_sends_yyyymmdd_wire_format`.

---

## 9. SnapshotService Integration Flow

```text
POST /api/v1/seatmap-snapshots (cinema_id, session_id, show_date, optional cgv_room_label hint)
  ├─ [OUTSIDE DB TX] CGVScheduleBridge.lookup_session_room(cinema_id, session_id, show_date)
  │    └─ Extract authoritative server room label (compare client hint for diagnostics only)
  ├─ [OUTSIDE DB TX] CGVSessionManager.get_seatmap_with_session(cinema_id, show_date, session_id)
  ├─ [OUTSIDE DB TX] CGVNormalizer.normalize_seatmap(...)
  └─ [SINGLE ATOMIC DB TX]
       ├─ PricingConfigRepository.get_active_config(session)
       ├─ PricingService.calculate_seatmap(...)
       ├─ SnapshotRepository.create_source_snapshot(...)
       ├─ SnapshotRepository.create_pricing_snapshot(...)
       ├─ CGVRoomResolutionService.resolve_room_label(session, cinema_id, server_room_label)
       └─ RoomResolutionService.persist_snapshot_room_context(...)
            └─ Bind exact historical room_id + current publication_id + model_version_id (if published)
```

---

## 10. Transaction and Locking Guarantees

- Both CGV HTTP calls (`get_cinema_schedules` and `get_seatmap_with_session`) execute **strictly before** `_atomic_transaction(session)` opens. Verified empirically in `test_snapshot_schedule_bridging_full_integration` asserting `session.in_transaction() is False` during both network calls.
- Source snapshot, pricing snapshot, and `snapshot_room_contexts` are written inside a single atomic transaction; any persistence failure rolls back all three records together (verified in Case 27).
- `GET` snapshot endpoints and `refresh_pricing()` never invoke `CGVScheduleBridge` or `CGVSessionManager` (verified in Cases 28–29).

---

## 11. Resolution Outcome Handling

All four `RoomLabelResolutionOutcome` values persist faithfully into `snapshot_room_contexts.resolution_status`:
- `RESOLVED`: persists `resolved_room_id`, `cgv_room_label`, and (when published) `resolved_model_version_id` and `publication_id`.
- `UNRESOLVED`: persists `resolved_room_id = None`, `resolved_model_version_id = None`, `publication_id = None`.
- `AMBIGUOUS`: persists `AMBIGUOUS` with null room/model/publication references.
- `CONFLICT`: persists `CONFLICT` with null room/model/publication references (enabled cleanly by migration `0005`).

---

## 12. `SYSTEM_MIGRATED` Provenance Handling

When an exact raw label matches an active `SYSTEM_MIGRATED` mapping:
- Resolution succeeds as `RESOLVED` with `mapping_type = RoomMappingType.SYSTEM_MIGRATED`.
- Confidence remains capped at `0.75` (`CONFIDENCE_SYSTEM_MIGRATED_RAW`).
- Warning `SYSTEM_MIGRATED_UNVERIFIED_PROVENANCE` is preserved in `SnapshotBundle.room_resolution.warnings`.
- The mapping is never silently upgraded to `MANUAL_VERIFIED`.

---

## 13. Behavior When No Model Publication Exists

When a physical room resolves cleanly (`RESOLVED`) but has no current record in `room_model_publications`:
- Snapshot creation succeeds normally.
- `snapshot_room_contexts` persists `resolution_status = 'RESOLVED'`, `resolved_room_id = room.id`, `resolved_model_version_id = None`, `publication_id = None`.
- No model or publication is fabricated.

---

## 14. Failure Behavior When Schedule Lookup Fails

If the schedule API times out, errors, returns malformed data, lacks the session, or lacks a room label:
- Seatmap snapshot creation continues normally as long as the seatmap fetch succeeds.
- `snapshot_room_contexts` persists `resolution_status = 'UNRESOLVED'` with `cgv_room_label = None` and diagnostic warnings (e.g., `SCHEDULE_FETCH_FAILED`, `SCHEDULE_SESSION_NOT_FOUND`).
- Client-supplied `cgv_room_label` is **never** used as a fallback and triggers `CLIENT_ROOM_LABEL_IGNORED_UNTRUSTED`.
- If the seatmap request itself fails, existing `SnapshotService` exception behavior is preserved unchanged.

---

## 15. API Compatibility

- `CreateSeatMapSnapshotRequest` retains full backward compatibility with `{cinema_id, session_id, show_date}` and accepts optional `cgv_room_label` strictly as a non-authoritative diagnostic hint.
- `SeatMapSnapshotApiResponse` and `SeatMapSnapshotData` remain unchanged and backward compatible.
- `GET /api/v1/seatmap-snapshots/{id}` and `GET /api/v1/seatmap-snapshots/latest` remain strictly read-only and DB-only.

---

## 16. Test Files and Exact Test Counts

| Test File | Implemented | Executed | Passed | Skipped | Failed | Live CGV Required |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| `tests/test_schedule_bridge_and_cache.py` | 14 | 14 | 14 | 0 | 0 | No |
| `tests/test_snapshot_schedule_integration.py` | 2 (covering Cases 16–31) | 2 | 2 | 0 | 0 | No |
| **Sprint 1B.3.3 Focused Total** | **16** | **16** | **16** | **0** | **0** | **No** |

Command executed:
```powershell
uv run pytest tests/test_schedule_bridge_and_cache.py tests/test_snapshot_schedule_integration.py
# Result: 16 passed in 2.16s
```

---

## 17. Full Regression Test Results

Command executed:
```powershell
uv run pytest
```

- **Collected:** 245 items
- **Executed:** 243
- **Passed:** 243
- **Skipped:** 2 (opt-in live CGV integration tests requiring live credentials in `test_cgv_integration.py` and `test_multi_cinema_verification.py`)
- **Failed:** 0
- **Runtime:** 19.44s

---

## 18. Alembic Current Head

```powershell
uv run alembic heads
# Output: 0005_allow_conflict_snapshot_room_status (head)
```

---

## 19. Database Migration Added

**Yes — 1 minimal, backward-compatible migration added (`0005_allow_conflict_snapshot_room_status.py`).**
- **Concrete Limitation:** `ck_snapshot_room_contexts_status` from migration `0003` only permitted `('RESOLVED', 'UNRESOLVED', 'AMBIGUOUS', 'UNREGISTERED')`, making it impossible to persist `CONFLICT` outcomes produced by `CGVRoomResolutionService` (required by Acceptance Case 22).
- **Change:** Additive check-constraint update adding `'CONFLICT'` to the allowed values.
- **Safety:** Migrations `0001`–`0004` were untouched; `downgrade()` cleanly restores the original constraint; no destructive operations were executed against `cgv_booking_dev` (verified in isolated PostgreSQL test schemas).

---

## 20. Live CGV Calls Made

**None (0).** All unit and integration tests used mocked CGV adapters/transports and deterministic fixtures. No live CGV verification is claimed.

---

## 21. Known Limitations and Deferred Work

1. **Admin Mapping Management APIs:** Manual verification, conflict resolution, and alias CRUD endpoints remain deferred to **Sprint 1B.3.4**.
2. **Response Schema Room Metadata Exposure:** `SnapshotBundle` now exposes `room_context` and `room_resolution` internally; exposing room-resolution diagnostics in public REST responses can be finalized once frontend/admin API contracts are scheduled.
3. **Process-Local Cache:** `CinemaScheduleCache` is intentionally in-memory per process; multi-worker deployments will maintain independent bounded caches with identical correctness semantics.

> [!IMPORTANT]
> **Sprint 1B.3.3 is complete and verified.** Sprint 1B.3.4 has **NOT** been started. Stopping here for architecture review.
