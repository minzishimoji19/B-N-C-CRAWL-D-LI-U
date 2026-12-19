# POST-SPRINT 1B.3.4 — POSTGRESQL CLOCK SEMANTICS & PUBLICATION TIMESTAMP AUDIT

**Project:** CGV 3D Booking Assistance Platform  
**Audit Type:** Read-Only Architecture & Test Verification Audit  
**Date:** 2026-11-23  
**Scope:** PostgreSQL `clock_timestamp()` semantics, lock ordering, publication intervals, and historical asset authorization  
**Code / Migration / DB Changes:** None (strictly read-only audit)

---

## 1. Executive Summary

This audit examines the PostgreSQL clock usage introduced in Sprint 1B.3.4 across `src/app/db/clock.py`, `src/app/services/publication_service.py`, `src/app/repositories/snapshot_room_context_repository.py`, `src/app/assets/delivery.py`, and their corresponding tests.

### Core Verdict
1. **Concurrency & Authorization Invariants Are Sound Under Normal Clock Progression:** Parent-room row locking (`FOR UPDATE` vs `FOR SHARE`), transaction boundaries, fail-closed `context.created_at` checks, and zero-tolerance `[effective_from, effective_to)` enforcement are correctly implemented and verified by tests.
2. **Documentation Overclaim Identified (`clock_timestamp()` Is Not Monotonic):** `src/app/db/clock.py` currently states that `clock_timestamp()` *"guarantees strict monotonic ordering across lock-serialized transactions."* This is **factually incorrect**. `clock_timestamp()` reads the PostgreSQL host's OS **wall clock** (`CLOCK_REALTIME` / `gettimeofday()`), which can step backward during NTP corrections, VM live-migration clock resyncs, or administrative clock adjustments.
3. **Practical vs. Theoretical Risk Assessment:**
   - **Practical correctness under normal NTP slew (`chrony`/`ntpd` slewing):** High. Replacing multi-node Python `datetime.now()` and transaction-start `now()` with single-server PostgreSQL `clock_timestamp()` eliminates the primary real-world sources of clock skew and lock-wait timestamp inversion.
   - **Residual wall-clock rollback risk:** Real (not purely theoretical in virtualized/cloud environments if NTP stepping is enabled). A backward OS clock jump on the PostgreSQL server can cause: (a) a newly bound snapshot context to record `context.created_at < publication.effective_from`, causing future historical asset authorization to fail; (b) `unpublish_room()`/`publish_version()` to fail with `ck_room_model_publications_effective_dates` violation; or (c) an `unpublish` followed by `publish` to create overlapping publication intervals.

---

## 2. Clock Semantics Verification

### 2.1 Does `clock_timestamp()` guarantee monotonicity?
**No.**

| Property | Wall-Clock Time (`clock_timestamp()` / `CLOCK_REALTIME`) | Monotonic Time (`CLOCK_MONOTONIC` / DB Sequence) |
| :--- | :--- | :--- |
| **Purpose** | Represents UTC calendar date/time | Represents elapsed time or strict causal order |
| **Can jump backward?** | **Yes** (NTP hard step, VM clock sync, manual OS adjustment) | **No** (within a host boot / PostgreSQL sequence) |
| **Can jump forward?** | **Yes** | No (continuous ticks / sequential increments) |
| **PostgreSQL behavior** | `clock_timestamp()` reads live OS wall clock at statement execution | Not natively exposed as a `timestamptz` |

What `clock_timestamp()` **actually** guarantees compared to alternatives:
- Eliminates **cross-host application clock skew** (single PostgreSQL server clock instead of N FastAPI worker clocks).
- Eliminates **transaction-start inversion** (unlike PostgreSQL `now()` / `CURRENT_TIMESTAMP`, which freezes at `BEGIN` and would stamp a lock-waiting snapshot transaction with an older timestamp than a publication committed while it waited).

It does **not** guarantee monotonicity against backward wall-clock steps.

### 2.2 Can PostgreSQL system clock adjustments move timestamps backward?
**Yes.** If the OS real-time clock on the PostgreSQL server steps backward, subsequent `SELECT clock_timestamp()` calls return values earlier than previously persisted timestamps.

### 2.3 Are both publication transitions and snapshot context binding obtained from the same PostgreSQL clock?
**Yes**, on all service-layer paths:
- `PublicationService.publish_version()` (`src/app/services/publication_service.py:105`): calls `now = await get_db_clock_timestamp(session)` and supplies `effective_to=now` to `expire_current_for_room()` and `effective_from=now` to `create_publication()`.
- `PublicationService.unpublish_room()` (`src/app/services/publication_service.py:151`): calls `now = await get_db_clock_timestamp(session)` and supplies `effective_to=now` to `expire_current_for_room()`.
- `SnapshotRoomContextRepository.create_context()` (`src/app/repositories/snapshot_room_context_repository.py:60`): calls `await get_db_clock_timestamp(session)` whenever `created_at` is not explicitly provided.

**Minor observation (non-authoritative column / direct repo calls):**
- In `PublicationRepository.create_publication()` (`src/app/repositories/publication_repository.py:47,59`), `RoomModelPublicationRecord.created_at` (not used in authorization) still uses Python `datetime.now(timezone.utc)`, and direct repository calls omitting `effective_from` or `effective_to` default to Python `datetime.now(timezone.utc)`. All `PublicationService` calls explicitly pass the PostgreSQL `clock_timestamp()`.

### 2.4 Are timestamps obtained only after acquiring the parent room lock?
**Yes.**

| Operation | Lock Acquired First | Timestamp Acquired After Lock |
| :--- | :--- | :--- |
| `PublicationService.publish_version()` | `RoomRepository.lock_for_update()` (`FOR UPDATE`, line 78) + `RoomModelRepository.lock_version_for_update()` (line 83) | `get_db_clock_timestamp()` (line 105) |
| `PublicationService.unpublish_room()` | `RoomRepository.lock_for_update()` (`FOR UPDATE`, line 148) | `get_db_clock_timestamp()` (line 151) |
| `RoomResolutionService.persist_snapshot_room_context()` | `RoomRepository.lock_for_share()` (`FOR SHARE`, line 315) | `create_context()` -> `get_db_clock_timestamp()` (line 356) |
| `RoomResolutionService.create_snapshot_room_context()` | `RoomRepository.lock_for_share()` (`FOR SHARE`, line 201) | `create_context()` -> `get_db_clock_timestamp()` (line 226) |

### 2.5 Can a snapshot context timestamp ever precede the `effective_from` of the publication it references?
- **Under normal forward-moving wall clock:** **No.** Lock serialization guarantees `clock_timestamp()` for the snapshot executes strictly after the publication transaction commits.
- **Under a backward PostgreSQL OS clock step:** **Yes.**
  1. `publish_version()` commits $P_2$ with `effective_from = 12:00:05.000`.
  2. PostgreSQL OS wall clock steps backward by 2s to `12:00:03.000`.
  3. Snapshot acquires `FOR SHARE`, reads $P_2$, calls `clock_timestamp()` -> `12:00:03.000`, and persists `SnapshotRoomContextRecord(publication_id=P2.id, created_at=12:00:03.000)`.
  4. Subsequent `issue_historical_snapshot_asset_token()` / `authorize_asset_delivery()` evaluates `publication.effective_from > context.created_at` (`12:00:05 > 12:00:03`) and **rejects** the valid historical snapshot with `AssetDeliveryForbiddenError`.
- **Converse backward-step failure:** If a snapshot binds $P_1$ (`effective_from = 12:00:00`) at `12:00:05`, the clock steps back to `12:00:03`, and `publish_version()` retires $P_1$ with `effective_to = 12:00:03`, PostgreSQL accepts `12:00:03 >= 12:00:00`, but the already-committed snapshot (`12:00:05 >= 12:00:03`) is retroactively rejected!

### 2.6 Can an unpublish/publish sequence create overlapping or reversed publication intervals?
- **Reversed single-row interval (`effective_to < effective_from`):** Prevented at the database layer by `ck_room_model_publications_effective_dates` (`effective_to IS NULL OR effective_to >= effective_from`). Under a backward clock step, `publish_version()` fails with `PublicationConflictError` and `unpublish_room()` fails with `RoomPersistenceError` until the clock advances past `effective_from`.
- **Overlapping intervals across consecutive publications:** **Yes, under a backward clock step during `unpublish` -> `publish`.**
  1. $P_1$ is published at `12:00:00` and unpublished at `12:00:10` -> $[12:00:00, 12:00:10)$.
  2. Clock steps backward to `12:00:05`.
  3. $P_2$ is published at `12:00:05` -> $[12:00:05, \infty)$.
  4. $P_1$ and $P_2$ overlap on $[12:00:05, 12:00:10)$ because `room_model_publications` enforces at most one `is_current = true` row (`ix_room_model_publications_single_current`), not a PostgreSQL `EXCLUDE USING gist` range-disjointness constraint.
  - Note: Direct `publish_version()` replacement (without unpublish) reuses a single `now` for both `P1.effective_to` and `P2.effective_from`, so it cannot create an overlap between $P_1$ and $P_2$.

### 2.7 Is timezone awareness consistent throughout persistence and comparison?
**Yes.**
- Database columns (`room_model_publications.effective_from`, `effective_to`, `created_at`; `snapshot_room_contexts.created_at`) are all PostgreSQL `TIMESTAMPTZ` (`DateTime(timezone=True)`).
- `get_db_clock_timestamp()` normalizes returned values to UTC (`tzinfo=timezone.utc`).
- Pydantic domain models enforce UTC via `_ensure_utc()`.
- `asyncpg` returns timezone-aware UTC `datetime` instances, so comparisons in `src/app/assets/delivery.py` are strictly aware-to-aware UTC.

---

## 3. Concurrency Invariants & Exact Lock/Timestamp Sequence

```
PublicationService.publish_version(room_id, v2)     RoomResolutionService.persist_snapshot_room_context()
───────────────────────────────────────────────     ─────────────────────────────────────────────────────
(No CGV HTTP calls inside DB tx)                    1. CGV Schedule & Seatmap HTTP calls (OUTSIDE DB TX)
                                                    2. BEGIN atomic DB transaction
                                                    3. INSERT source_snapshot & pricing_snapshot
1. BEGIN atomic DB transaction                      4. SELECT cgv_room_mappings (read-only)
2. SELECT cinema_rooms ... FOR UPDATE  <───┐
3. SELECT room_model_versions ... FOR UPDATE        5. SELECT cinema_rooms ... FOR SHARE ──┐
4. SELECT clock_timestamp() -> T_pub       │           (BLOCKS until FOR UPDATE commits)   │
5. UPDATE room_model_publications          │                                               │
   SET is_current=false, effective_to=T_pub│                                               │
6. INSERT room_model_publications          │                                               │
   (effective_from=T_pub, is_current=true) │                                               │
7. COMMIT (releases FOR UPDATE) ───────────┴───────────────────────────────────────────────┘
                                                    6. Unblocks, acquires FOR SHARE on cinema_rooms
                                                    7. SELECT current publication -> returns P2
                                                    8. SELECT clock_timestamp() -> T_ctx
                                                    9. INSERT snapshot_room_contexts (created_at=T_ctx)
                                                   10. COMMIT (releases FOR SHARE)
```

### Verified Concurrency Properties
- **Exclusive vs. Shared Locking:** Verified. `PublicationService` uses `lock_for_update()` (`FOR UPDATE`); `RoomResolutionService` uses `lock_for_share()` (`with_for_update(read=True)` -> `FOR SHARE`).
- **Serialization:** Verified. `FOR SHARE` and `FOR UPDATE` conflict in PostgreSQL, serializing publication transitions against snapshot bindings while allowing concurrent snapshots on the same room to run in parallel.
- **No Mid-Binding Publication Mutation:** Verified. While `RoomResolutionService` holds `FOR SHARE`, `PublicationService` blocks on `FOR UPDATE` until the snapshot transaction commits.
- **No DB Locks During CGV HTTP Calls:** Verified. `SnapshotService.fetch_and_create_snapshot()` completes schedule lookup, seatmap fetch, and normalization before entering `async with _atomic_transaction(session):`.
- **Historical Immutability:** Verified. `SnapshotRoomContextRepository` exposes no update or delete methods; `source_snapshot_id` has a `UNIQUE` constraint; FKs use `ON DELETE RESTRICT`.

---

## 4. Historical Authorization Verification (`src/app/assets/delivery.py`)

Both `issue_historical_snapshot_asset_token()` (lines 97–178) and `authorize_asset_delivery()` (lines 181–311) were inspected line-by-line:

| Security / Consistency Check | `issue_historical_snapshot_asset_token()` | `authorize_asset_delivery()` |
| :--- | :--- | :--- |
| Uses `context.created_at` exclusively | **PASS** (lines 156–166) | **PASS** (lines 272–282) |
| Missing `context.created_at` fails closed | **PASS** (raises `AssetDeliveryForbiddenError`) | **PASS** (raises `AssetDeliveryForbiddenError`) |
| Zero fallback to `snapshot.created_at` | **PASS** | **PASS** |
| Strict `[effective_from, effective_to)` check | **PASS** | **PASS** |
| Zero ±5-second or hidden tolerance | **PASS** | **PASS** |
| Room / version / publication / snapshot relational binding | **PASS** (4-table join + ownership checks) | **PASS** (HMAC claims + 3-table join + ownership checks) |
| Model version status gate (`VALIDATED` / `DEPRECATED`) | **PASS** (lines 139–145) | **PASS** (lines 231–235) |
| HMAC-SHA256 token + SHA-256 & byte-size storage check | **PASS** (mints HMAC with `asset_sha256`) | **PASS** (`verify_capability_token` + lines 294–300) |

---

## 5. Test Coverage & Backwards-Clock Testability

### Existing Test Coverage Audit

| Requirement | Covered? | Test Evidence |
| :--- | :---: | :--- |
| Snapshot binding during concurrent publication change | **Yes** | `tests/test_snapshot_publication_concurrency.py::test_concurrent_publication_switch_and_snapshot_creation` |
| Context created immediately after publication transition | **Yes** | `tests/test_historical_asset_authorization_audit.py::test_historical_asset_authorization_exact_timestamp_semantics` |
| Exact interval boundary (`created_at == effective_to == next.effective_from`) | **Yes** | `tests/test_historical_asset_authorization_audit.py` |
| Missing `context.created_at` fails closed (no `snapshot.created_at` fallback) | **Yes** | `tests/test_provenance_and_timestamps.py::test_missing_context_created_at_fails_closed_no_snapshot_fallback` |
| Expired publication rejection (including +1s past `effective_to`) | **Yes** | `tests/test_provenance_and_timestamps.py::test_provenance_persistence_all_outcomes_rollback_and_clock_authority` |
| Premature publication rejection (including -1s before `effective_from`) | **Yes** | `tests/test_provenance_and_timestamps.py` & `tests/test_historical_asset_authorization_audit.py` |
| Backward clock step simulation | **No** | Not currently tested; `get_db_clock_timestamp()` is called directly rather than injected. |

### Backwards Clock Testability Analysis
- Testing backward clock adjustments cleanly without mutating host OS time requires injecting an optional clock callable (e.g., `clock_fn: Callable[[AsyncSession], Awaitable[datetime]] = get_db_clock_timestamp`) or monkeypatching `get_db_clock_timestamp` in unit/integration tests.
- Importantly, **testability alone does not solve wall-clock non-monotonicity** — production code should not introduce artificial clock behavior just to pass tests; rather, any remediation must address how the database write path handles a clock value earlier than a prior locked row's timestamp.

---

## 6. Identified Risks & Minimal Recommended Remediation

| # | Finding | Practical Impact | Recommended Minimal Remediation (Future Follow-Up) |
| :-: | :--- | :--- | :--- |
| **1** | **Misleading docstring in `src/app/db/clock.py`** claims `clock_timestamp()` guarantees *"strict monotonic ordering"*. | Low (documentation accuracy; risks future engineers assuming monotonicity). | Correct the docstring to state accurately that `clock_timestamp()` provides a single authoritative PostgreSQL wall clock at statement execution (preventing multi-node skew and transaction-start inversion), not OS-step-proof monotonicity. |
| **2** | **Backward OS clock step on PostgreSQL host** can produce `context.created_at < publication.effective_from`, `effective_to < effective_from` constraint failures, or overlapping `unpublish`->`publish` intervals. | Low in properly configured NTP-slewing environments (e.g., `chrony` with `makestep` disabled after boot); Medium on VMs with aggressive clock stepping. | 1. **Operations:** Configure NTP slewing (no backward steps after boot) on the PostgreSQL host.<br>2. **Optional defensive clamping (no schema change):** While holding the parent room lock, compute `binding_ts = max(db_ts, publication.effective_from)` in `RoomResolutionService` (when a publication is bound), and in `PublicationService` clamp `now` against `max(latest_effective_from, latest_effective_to)` of the room's most recent publication. |
| **3** | **`PublicationRepository.create_publication()` sets `created_at` via Python `datetime.now()`** while `effective_from` uses PostgreSQL `clock_timestamp()`. | Negligible (authorization uses `effective_from`/`effective_to`, not `publication.created_at`). | Pass `created_at=now` or use `eff_from` so all timestamps on a publication row share the same PostgreSQL clock source. |
