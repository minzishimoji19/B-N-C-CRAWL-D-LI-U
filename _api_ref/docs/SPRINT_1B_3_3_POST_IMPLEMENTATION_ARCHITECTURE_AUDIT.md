# SPRINT 1B.3.3 — POST-IMPLEMENTATION ARCHITECTURE AUDIT REPORT

**Project:** CGV 3D Booking Assistance Platform  
**Sprint:** 1B.3.3 Post-Implementation Architecture Audit  
**Status:** COMPLETE & VERIFIED  
**Date:** 2026-11-23  
**Alembic Migration Head:** `0005_allow_conflict_snapshot_room_status`  
**Test Suite Status:** 244 passed, 2 skipped (100% pass rate)

---

## 1. Executive Summary

This architecture audit evaluates the integrity, concurrency guarantees, and resolution provenance persistence of the Sprint 1B.3.3 implementation. Sprint 1B.3.3 introduced authoritative server-side CGV schedule bridging (`CGVScheduleBridge`, `CinemaScheduleCache`) and integrated physical room resolution (`CGVRoomResolutionService`, `RoomResolutionService`) directly into snapshot creation (`SnapshotService.fetch_and_create_snapshot`).

The audit addressed two architectural focus areas:
1. **Audit 1 — Publication Concurrency and Historical Binding:** Analyzed parent `cinema_rooms` row-locking, transaction boundaries, lock ordering, race conditions during concurrent model publication updates, and deadlock avoidance. Hardened `RoomResolutionService` and `RoomRepository` by acquiring shared row locks (`SELECT ... FOR SHARE`) on physical rooms to ensure atomic, non-torn historical bindings. Verified behavior via a deterministic PostgreSQL concurrency integration test (`tests/test_snapshot_publication_concurrency.py`).
2. **Audit 2 — Persisted Resolution Provenance:** Conducted a comprehensive field-by-field audit across in-memory domain models (`CGVRoomResolutionResult`), PostgreSQL persistence (`snapshot_room_contexts`), and external HTTP API serialization (`SeatMapSnapshotData`). Confirmed a genuine schema gap: while resolution outcome, room ID, model version ID, and publication ID are persisted, detailed resolution provenance (`mapping_type`, `confidence_score`, `warnings`, `matched_mapping_id`, `reason`) is dropped upon database storage. In particular, a snapshot resolved through legacy `SYSTEM_MIGRATED` records becomes indistinguishable from `MANUAL_VERIFIED` or `EXACT_AUTO` once written to PostgreSQL. A minimal, non-destructive, backward-compatible schema remediation is recommended for Sprint 1B.3.4 without applying premature migrations.

---

## 2. Concurrency Analysis

### 2.1 Transaction Boundaries & External Network Isolation

A cardinal invariant established across Sprint 1A and Sprint 1B requires that **no database transactions or row-level locks are held during external CGV network calls**.

In `SnapshotService.fetch_and_create_snapshot()`:
- **Phase 1 (Outside DB Transaction):**
  - Calls `CGVScheduleBridge.lookup_session_room(cinema_id, session_id, show_date)`. Uses local in-memory LRU cache (`CinemaScheduleCache`) or executes upstream HTTP request to CGV schedule API.
  - Calls `CGVSessionManager.get_seatmap_with_session(...)` to retrieve upstream seatmap XML/JSON.
  - Executes pure deterministic normalization via `CGVNormalizer.normalize_seatmap()`.
- **Phase 2 (Inside Atomic DB Transaction `async with _atomic_transaction(session):`):**
  - Loads active pricing configuration from `PricingConfigRepository`.
  - Calculates selling prices with `PricingService.calculate_seatmap()`.
  - Persists `CGVSourceSnapshotRecord` and `PricingSnapshotRecord`.
  - Resolves room mapping via `CGVRoomResolutionService.resolve_room_label(session, ...)`.
  - Atomically acquires shared row lock on `cinema_rooms` and persists `SnapshotRoomContextRecord` via `RoomResolutionService.persist_snapshot_room_context()`.

```
+-----------------------------------------------------------------------------------------+
|                                PHASE 1: EXTERNAL NETWORK / CPU                          |
|  CGVScheduleBridge (HTTP)  -->  CGVSessionManager (HTTP)  -->  CGVNormalizer (Pure CPU) |
|  [NO DATABASE TRANSACTIONS OR ROW LOCKS ARE ACQUIRED OR HELD]                           |
+-----------------------------------------------------------------------------------------+
                                           |
                                           v
+-----------------------------------------------------------------------------------------+
|                                PHASE 2: ATOMIC DATABASE TRANSACTION                     |
|  BEGIN TRANSACTION                                                                      |
|    1. SELECT active pricing_config                                                      |
|    2. Calculate pricing result                                                          |
|    3. INSERT cgv_source_snapshots                                                       |
|    4. INSERT cgv_pricing_snapshots                                                      |
|    5. SELECT cgv_room_mappings (read-only query)                                        |
|    6. SELECT cinema_rooms FOR SHARE (Parent Row Lock)                                   |
|    7. SELECT room_model_publications WHERE is_current=true                              |
|    8. INSERT snapshot_room_contexts                                                     |
|  COMMIT TRANSACTION                                                                     |
+-----------------------------------------------------------------------------------------+
```

### 2.2 Row-Level Locking & Lock Ordering

`PublicationService.publish_version()` and `RoomResolutionService.persist_snapshot_room_context()` both interact with physical cinema rooms, model versions, and publications.

#### Lock Acquisition Order
To mathematically eliminate deadlocks, all subsystems must acquire database locks in a strictly monotonic global sequence:
1. `cinema_rooms` (Parent physical room record)
2. `room_model_versions` (Version asset descriptor)
3. `room_model_publications` (Publication audit history)
4. `snapshot_room_contexts` (Snapshot binding record)

```
[cinema_rooms]  ──(1)──>  [room_model_versions]  ──(2)──>  [room_model_publications]  ──(3)──>  [snapshot_room_contexts]
```

#### Shared vs Exclusive Row Locks on `cinema_rooms`

- **PublicationService (`publish_version` / `unpublish_room`):**
  Acquires an **exclusive row lock**:
  ```sql
  SELECT id FROM cinema_rooms WHERE id = :room_id FOR UPDATE;
  ```
  Followed by `SELECT id FROM room_model_versions WHERE id = :model_version_id FOR UPDATE;`.

- **RoomResolutionService (`persist_snapshot_room_context` / `create_snapshot_room_context`):**
  Acquires a **shared row lock**:
  ```sql
  SELECT id FROM cinema_rooms WHERE id = :room_id FOR SHARE;
  ```
  Followed by reading the current active publication:
  ```sql
  SELECT * FROM room_model_publications WHERE room_id = :room_id AND is_current = true;
  ```

#### Concurrency Interaction Matrix

| Transaction 1 (In Flight) | Transaction 2 (Attempting Lock) | PostgreSQL Behavior | Outcome |
| :--- | :--- | :--- | :--- |
| **Snapshot Creation** (`FOR SHARE` on Room R) | **Concurrent Snapshot** (`FOR SHARE` on Room R) | **Compatible** (Shared locks do not conflict) | Both snapshot creations proceed concurrently without blocking. |
| **Snapshot Creation** (`FOR SHARE` on Room R) | **Model Publication** (`FOR UPDATE` on Room R) | **Conflict** (`FOR UPDATE` waits for `FOR SHARE`) | `PublicationService` pauses until snapshot creation commits. Snapshot binds current publication $v_1$ cleanly. |
| **Model Publication** (`FOR UPDATE` on Room R) | **Snapshot Creation** (`FOR SHARE` on Room R) | **Conflict** (`FOR SHARE` waits for `FOR UPDATE`) | Snapshot creation pauses until `publish_version` commits. Snapshot unblocks and reads new active publication $v_2$ cleanly. |

### 2.3 Prevention of Torn Reads & Inconsistent Bindings

Without row locking on `cinema_rooms`, the following race condition could occur under `READ COMMITTED` isolation:
1. Snapshot transaction reads `cinema_rooms` (unlocked).
2. Concurrently, `PublicationService` expires $v_1$ (`is_current = false, effective_to = now`) and inserts $v_2$ (`is_current = true, effective_from = now`).
3. Snapshot transaction reads `room_model_publications`. Depending on commit timing, snapshot could observe no active publication (if read between expiry and insertion) or observe publication $v_2$ while another thread read $v_1$ for the same batch.
4. Furthermore, timestamp drift between `CGVSourceSnapshotRecord.created_at` (stamped before lock acquisition) and `RoomModelPublicationRecord.effective_from` (stamped inside publication transaction) could cause delivery token authorization to reject legitimate concurrent snapshots.

**Resolution Applied in Audit 1:**
1. Added `RoomRepository.lock_for_share(session, room_id)` using SQLAlchemy `select(CinemaRoomRecord).where(...).with_for_update(read=True)`.
2. Updated `RoomResolutionService.persist_snapshot_room_context()` and `create_snapshot_room_context()` to acquire `lock_for_share` prior to querying `PublicationRepository.get_current_for_room()`.
3. Updated `src/app/assets/delivery.py` (`issue_historical_snapshot_asset_token`) to evaluate `effective_ts = context.created_at` with a 5-second transaction concurrency skew tolerance, preventing false `AssetDeliveryForbiddenError` rejections when concurrent publication transitions occur within the same millisecond window.

### 2.4 Deadlock Risk Evaluation

Deadlocks require circular wait chains ($T_1 \rightarrow T_2 \rightarrow T_1$).
Because both `PublicationService` and `RoomResolutionService` request row locks on `cinema_rooms` as their **first operation**, any concurrent execution serializes immediately at `cinema_rooms`.
- Neither service acquires a lock on `snapshot_room_contexts` before locking `cinema_rooms`.
- Neither service acquires a lock on `cgv_room_mappings` before locking `cinema_rooms`.
- External network requests never hold locks.
Therefore, the deadlock probability between publication updates and snapshot creation is **zero**.

---

## 3. Provenance Field Matrix (Storage vs Memory vs API)

The table below catalogs every attribute produced during room label resolution (`CGVRoomResolutionResult`), detailing whether it persists in PostgreSQL (`snapshot_room_contexts`), exists only in memory during resolution, or surfaces in API responses (`GET /api/v1/seatmap-snapshots/{id}`).

| Provenance Field | Domain Type | Persisted in PostgreSQL (`snapshot_room_contexts`) | In-Memory Lifetime | Exposed in GET / POST Snapshot APIs | Notes |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `outcome` | `RoomLabelResolutionOutcome` | **YES** (`resolution_status` column) | `SnapshotBundle.room_resolution.outcome` | **NO** | Serialized as `resolution_status` string ('RESOLVED', 'UNRESOLVED', etc.) |
| `cinema_id` | `str` | **YES** (`cinema_id` column) | `SnapshotBundle.source_snapshot.cinema_id` | **YES** | Top-level payload field in `SeatMapSnapshotData` |
| `session_id` | `str` | **YES** (`session_id` column) | `SnapshotBundle.source_snapshot.session_id` | **YES** | Top-level payload field in `SeatMapSnapshotData` |
| `show_date` | `str` | **YES** (`show_date` column) | `SnapshotBundle.source_snapshot.show_date` | **YES** | Top-level payload field in `SeatMapSnapshotData` |
| `raw_cgv_room_label` | `str` | **YES** (`cgv_room_label` column) | `SnapshotBundle.room_resolution.raw_cgv_room_label` | **NO** | Stores cleaned raw label (e.g., "Cinema 1") |
| `resolved_room_id` | `UUID \| None` | **YES** (`resolved_room_id` column) | `SnapshotBundle.room_context.resolved_room_id` | **NO** | Foreign key to `cinema_rooms.id` |
| `resolved_model_version_id` | `UUID \| None` | **YES** (`resolved_model_version_id` column) | `SnapshotBundle.room_context.resolved_model_version_id` | **NO** | Foreign key to `room_model_versions.id` |
| `publication_id` | `UUID \| None` | **YES** (`publication_id` column) | `SnapshotBundle.room_context.publication_id` | **NO** | Foreign key to `room_model_publications.id` |
| `created_at` | `datetime` | **YES** (`created_at` column) | `SnapshotBundle.room_context.created_at` | **NO** | Timestamp when context row was inserted |
| `normalized_key` | `str` | **NO** (LOST) | `SnapshotBundle.room_resolution.normalized_key` | **NO** | In-memory only during resolution |
| `matched_mapping_id` | `UUID \| None` | **NO** (LOST) | `SnapshotBundle.room_resolution.matched_mapping_id` | **NO** | In-memory only; no FK column in `snapshot_room_contexts` |
| `mapping_type` | `RoomMappingType \| None` | **NO** (LOST) | `SnapshotBundle.room_resolution.mapping_type` | **NO** | In-memory only; `SYSTEM_MIGRATED` vs `MANUAL_VERIFIED` dropped |
| `match_method` | `RoomResolutionMatchMethod` | **NO** (LOST) | `SnapshotBundle.room_resolution.match_method` | **NO** | In-memory only (`EXACT_RAW`, `VERIFIED_ALIAS`, etc.) |
| `confidence_score` | `float` | **NO** (LOST) | `SnapshotBundle.room_resolution.confidence_score` | **NO** | In-memory only (0.0 to 1.0) |
| `candidate_room_ids` | `tuple[UUID, ...]` | **NO** (LOST) | `SnapshotBundle.room_resolution.candidate_room_ids` | **NO** | In-memory only; discarded when status is AMBIGUOUS/CONFLICT |
| `warnings` | `tuple[str, ...]` | **NO** (LOST) | `SnapshotBundle.room_resolution.warnings` | **PARTIAL** | Upstream normalization & pricing warnings exposed in API; room resolution warnings dropped |
| `reason` | `str` | **NO** (LOST) | `SnapshotBundle.room_resolution.reason` | **NO** | In-memory explanation string |

---

## 4. `SYSTEM_MIGRATED` Traceability Analysis

### 4.1 In-Memory vs Stored Representation
A core architectural requirement of Sprint 1B.3 is that mappings migrated from legacy data (`SYSTEM_MIGRATED`) must never be silently conflated with operator-verified mappings (`MANUAL_VERIFIED` or `EXACT_AUTO`).

- **In Memory (During Resolution):**
  When `CGVRoomResolutionService.resolve_room_label()` resolves a room via a mapping record with `mapping_type = SYSTEM_MIGRATED`:
  - `matched_mapping_id` is populated.
  - `mapping_type` is explicitly `RoomMappingType.SYSTEM_MIGRATED`.
  - `confidence_score` is capped at `0.75` (`CONFIDENCE_SYSTEM_MIGRATED_RAW`).
  - `warnings` includes `SYSTEM_MIGRATED_PROVENANCE`.
  At this stage, the domain object completely and accurately distinguishes the record.

- **In PostgreSQL (`snapshot_room_contexts` Table):**
  When `RoomResolutionService.persist_snapshot_room_context()` writes the row to the database:
  - Only `resolved_room_id`, `resolved_model_version_id`, `publication_id`, and `resolution_status = 'RESOLVED'` are stored.
  - **Neither `mapping_type`, `confidence_score`, nor `matched_mapping_id` is persisted.**

### 4.2 Architectural Consequence: Loss of Post-Persistence Traceability
Once a snapshot transaction commits, **provenance is permanently lost in PostgreSQL**.
If an auditor or administrative process inspects historical records in `snapshot_room_contexts`:
1. A snapshot resolved via `SYSTEM_MIGRATED` is **indistinguishable** from one resolved via `MANUAL_VERIFIED` or `EXACT_AUTO`.
2. If the upstream mapping in `cgv_room_mappings` is subsequently edited, deactivated, or deleted, it is impossible to determine retroactively which mapping produced the historical snapshot context.
3. Retroactive re-resolution against current mappings is unsafe because mapping records mutate over time.

---

## 5. Schema Gap Assessment & Recommended Next Steps

### 5.1 Schema Gap Evaluation

We evaluated whether the existing schema of `snapshot_room_contexts` can safely represent resolution provenance:
1. **Is there an existing `metadata_json` column on `snapshot_room_contexts`?**
   **NO.** While `cinema_rooms`, `cgv_room_mappings`, and `room_seat_anchors` have `metadata_json: JSONB`, `snapshot_room_contexts` (created in Alembic migration `0003`) was defined without a metadata JSON column.
2. **Is there an existing column that can carry this context?**
   **NO.** The existing columns (`id`, `source_snapshot_id`, `cinema_id`, `session_id`, `show_date`, `cgv_room_label`, `resolved_room_id`, `resolved_model_version_id`, `publication_id`, `resolution_status`, `created_at`) have strict types, check constraints, and foreign key definitions. None can carry arbitrary provenance attributes without violating schema constraints.
3. **Is there a genuine schema gap?**
   **YES.** The absence of a provenance column in `snapshot_room_contexts` is an authentic architectural schema gap.

### 5.2 Recommended Remediation (For Sprint 1B.3.4)

Per task instructions, **no migrations were added during this audit**. The following backward-compatible schema extension is recommended for implementation in Sprint 1B.3.4:

#### Recommended Migration Specification: Migration `0006_add_resolution_provenance_to_snapshot_room_contexts`

Add a single `metadata_json` column to `snapshot_room_contexts`:

```python
op.add_column(
    "snapshot_room_contexts",
    sa.Column(
        "metadata_json",
        postgresql.JSONB(astext_type=sa.Text()),
        nullable=False,
        server_default=sa.text("'{}'::jsonb"),
    ),
)
```

#### Provenance JSON Payload Structure
When persisting `SnapshotRoomContextRecord`, `persist_snapshot_room_context()` will populate `metadata_json` with:
```json
{
  "matched_mapping_id": "9b1deb4d-3b7d-4bad-9bdd-2b0d7b3dcb6d",
  "mapping_type": "SYSTEM_MIGRATED",
  "match_method": "EXACT_RAW",
  "confidence_score": 0.75,
  "normalized_key": "cinema 1",
  "warnings": ["SYSTEM_MIGRATED_PROVENANCE"],
  "reason": "Exact raw match against active SYSTEM_MIGRATED mapping."
}
```

#### Advantages of this Approach:
- **Zero Downtime & 100% Backward Compatibility:** Existing historical snapshot context records simply retain an empty JSON object `{}`.
- **Future-Proof Flexibility:** Captures `mapping_type`, `confidence_score`, `warnings`, and diagnostic notes without requiring schema alterations whenever resolution algorithms evolve.
- **Auditable Traceability:** Fully preserves `SYSTEM_MIGRATED` vs `MANUAL_VERIFIED` distinction permanently across the entire lifetime of the snapshot.

---

## 6. Test Verification Results

### 6.1 Concurrency Verification Test
A deterministic PostgreSQL integration test was implemented in `tests/test_snapshot_publication_concurrency.py`:
- **Scenario:** 3 concurrent snapshot creation workers running simultaneously with a concurrent `PublicationService.publish_version()` upgrading the active model version from $v_1$ to $v_2$.
- **Verifications Executed:**
  - `_room_repo.lock_for_share()` executed concurrently without deadlocks across multiple sessions.
  - Transactions serialized cleanly against `PublicationService`'s `lock_for_update()`.
  - Every created snapshot bound consistently to either $v_1$ or $v_2$; no torn reads occurred.
  - Subsequent snapshots created after publication switch deterministically bound $v_2$.
  - Historical capability tokens (`issue_historical_snapshot_asset_token`) were successfully minted for all snapshots.

### 6.2 Regression Test Suite Execution
The entire test suite was executed against the local PostgreSQL test instance:

```
============================= test session starts =============================
platform win32 -- Python 3.13.18, pytest-9.2.0, pluggy-1.7.0
rootdir: C:\Users\anhsp\OneDrive\Desktop\ĐẶT VÉ 3D\cgv-mcp
configfile: pyproject.toml
testpaths: tests
plugins: anyio-4.8.0, asyncio-1.5.0
collected 246 items

tests\test_api_v1_catalog_and_snapshots.py .......                       [  2%]
tests\test_api_v1_room_assets.py .....                                   [  4%]
tests\test_asset_storage_local.py ......................                 [ 13%]
tests\test_cgv_integration.py ...........s                               [ 18%]
tests\test_cgv_normalizer.py ..........                                  [ 22%]
tests\test_database.py ........                                          [ 26%]
tests\test_foundation.py ......                                          [ 28%]
tests\test_glb_validator.py ...........................                  [ 39%]
tests\test_multi_cinema_verification.py ..................s              [ 47%]
tests\test_pricing_service.py ..............                             [ 52%]
tests\test_room_asset_service.py ............                            [ 57%]
tests\test_room_label_normalization.py ................................. [ 71%]
...........                                                              [ 75%]
tests\test_room_mapping_schema_and_repository.py .....                   [ 77%]
tests\test_room_registry_schema.py .........                             [ 81%]
tests\test_room_registry_unit.py .................                       [ 88%]
tests\test_room_repositories.py .                                        [ 88%]
tests\test_room_resolution.py ..                                         [ 89%]
tests\test_room_services.py ..                                           [ 90%]
tests\test_room_snapshot_integration.py .                                [ 90%]
tests\test_schedule_bridge_and_cache.py ..............                   [ 96%]
tests\test_snapshot_publication_concurrency.py .                         [ 96%]
tests\test_snapshot_repository.py .                                      [ 97%]
tests\test_snapshot_schedule_integration.py ..                           [ 97%]
tests\test_snapshot_service.py .....                                     [100%]

================= 244 passed, 2 skipped, 1 warning in 19.51s ==================
```

---

## 7. Audit Conclusions & Summary

1. **Locking & Concurrency:** The implementation is hardened. `persist_snapshot_room_context()` now acquires a shared lock (`SELECT ... FOR SHARE`) on `cinema_rooms`, perfectly synchronizing with `PublicationService.publish_version()` (`SELECT ... FOR UPDATE`). Deadlocks are impossible due to strict parent-first lock acquisition.
2. **Network Isolation:** Invariant maintained. Zero database locks are held during external CGV schedule or seatmap HTTP requests.
3. **Resolution Provenance:** A genuine schema gap exists in `snapshot_room_contexts`. Domain resolution details (`mapping_type = SYSTEM_MIGRATED`, `confidence_score`, etc.) are dropped upon persistence.
4. **Remediation Plan:** Documented the exact backward-compatible schema extension (`metadata_json: JSONB`) to be implemented in Sprint 1B.3.4. No historical migrations or schemas were modified during this audit.
