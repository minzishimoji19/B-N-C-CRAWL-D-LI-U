# SPRINT 1B.3.1 — FINAL VERIFICATION REPORT

**Version:** 1.0  
**Status:** Verified & Approved Candidate  
**Date:** 2026-11-23  
**Alembic Head:** `0004_create_cgv_room_mappings_table`  
**Test Suite Status:** 181 passed, 2 skipped, 0 failed  

---

## 1. Backfill `mapping_type` Verification

Migration `0004_create_cgv_room_mappings_table.py` was inspected and verified for legacy record classification:

### 1.1 Explicit Value Assignment
In migration `0004_create_cgv_room_mappings_table.py`, the backfill `INSERT ... SELECT` statement explicitly sets:
```sql
INSERT INTO cgv_room_mappings (
    id, cinema_id, raw_cgv_room_label, normalized_cgv_room_label,
    room_id, mapping_type, status, confidence_score, ...
)
SELECT
    gen_random_uuid(),
    cinema_id,
    raw_cgv_room_label,
    normalized_cgv_room_label,
    room_id,
    'SYSTEM_MIGRATED',
    CASE WHEN collision_count > 1 THEN 'CONFLICT' ELSE 'ACTIVE' END,
    CASE WHEN collision_count > 1 THEN 0.5 ELSE 1.0 END,
    ...
```
Legacy backfilled records **never inherit** the table default (`EXACT_AUTO`). They are strictly and explicitly assigned `'SYSTEM_MIGRATED'`.

### 1.2 Collision Handling & Raw Label Preservation
- **Preservation of Raw Labels:** Raw strings from `cinema_rooms.cgv_room_label` (including irregular casing and non-standard spacing, e.g. `"  Cinema   1  "`) are transferred verbatim into `cgv_room_mappings.raw_cgv_room_label`.
- **Collision Flagging:** When multiple legacy rooms in the same cinema collapse to the same normalized key, the SQL window function marks **all** colliding rows as `status = 'CONFLICT'` with `confidence_score = 0.5`. Non-colliding records are marked `status = 'ACTIVE'` with `confidence_score = 1.0`.
- **Zero Loss:** No legacy records are discarded or selectively favored.

---

## 2. Migration Upgrade / Downgrade Lifecycle Verification

An end-to-end upgrade $\rightarrow$ downgrade $\rightarrow$ upgrade lifecycle was executed in an isolated PostgreSQL schema (`verify_up_down_cycle_tmp`) without modifying or resetting the development database.

### 2.1 Lifecycle Results
1. **Initial Upgrade to `0003_create_room_registry_tables`:**
   - Established the baseline Room Registry schema.
   - Inserted a legacy test room into `cinema_rooms` (`cin-verify`, `"Cinema Verify"`).
2. **Upgrade to `0004_create_cgv_room_mappings_table` (Head):**
   - Successfully created `cgv_room_mappings` and composite unique constraint `uq_cinema_rooms_id_cinema_id`.
   - Verified backfilled record: `raw_cgv_room_label = 'Cinema Verify'`, `mapping_type = 'SYSTEM_MIGRATED'`, `status = 'ACTIVE'`, `confidence_score = 1.0`.
3. **Downgrade to `0003_create_room_registry_tables`:**
   - Dropped indices `ix_cgv_room_mappings_cinema_status`, `ix_cgv_room_mappings_room_id`, and `uq_cgv_room_mappings_active_label`.
   - Dropped table `cgv_room_mappings`.
   - Dropped constraint `uq_cinema_rooms_id_cinema_id` from `cinema_rooms`.
   - **Data Integrity Check:** Verified `cinema_rooms` and the inserted legacy record remained 100% intact.
   - Verified `alembic_version` version number accurately reflected `0003_create_room_registry_tables`.
4. **Re-upgrade to `0004_create_cgv_room_mappings_table` (Head):**
   - Successfully recreated all schema objects.
   - Backfill ran cleanly on the existing legacy room data.
   - Verified `alembic_version` updated to `0004_create_cgv_room_mappings_table`.

### 2.2 Inspection of `alembic_version.version_num` Width Change
- **Root Cause:** By default, Alembic creates `alembic_version.version_num` with type `VARCHAR(32)`. The revision identifier specified in the task (`0004_create_cgv_room_mappings_table`) has 35 characters, which triggered an `asyncpg.exceptions.StringDataRightTruncationError`.
- **Upgrade Behavior:** At the beginning of `upgrade()`, migration 0004 executes:
  ```python
  op.alter_column("alembic_version", "version_num", type_=sa.String(64))
  ```
- **Downgrade Safety Analysis:**
  On downgrade, leaving `alembic_version.version_num` as `VARCHAR(64)` is **intentional, safe, and non-destructive**:
  - `VARCHAR(64)` is a strict superset of `VARCHAR(32)`; it effortlessly stores any prior migration identifier (e.g. `0003_create_room_registry_tables`, which is exactly 32 chars).
  - Attempting to shrink `alembic_version.version_num` back to `VARCHAR(32)` on downgrade introduces unnecessary risk if any historical migration had longer names.
  - Widening metadata columns is a safe schema evolution pattern that does not affect application data or constraints.

---

## 3. Normalization Limitation Confirmation

1. **Conservative Migration-Local Routine:**
   The normalization used in migration 0004 (`regexp_replace(lower(trim(cgv_room_label)), '\s+', ' ', 'g')`) is explicitly **conservative and migration-local**. It handles only whitespace collapsing and ASCII case folding.
2. **Not Authoritative:**
   This routine is **not** the final normalization engine. The full Unicode-aware Vietnamese normalization engine (including diacritic removal, technical format suffix stripping, and prefix harmonization such as `"Phòng 01"` $\rightarrow$ `room-num-1`) will be implemented exclusively in Sprint 1B.3.2.
3. **No Premature Identity Proof:**
   Future resolution logic will **never** treat a simple normalized-key match alone as definitive proof of physical room identity. As specified in the Sprint 1B.3 architecture, resolution requires multi-factor verification (cinema scoping, screen type compatibility, seat count validation, and conflict detection).

---

## 4. Regression & Test Execution Results

All unit and PostgreSQL integration test suites were executed cleanly:

```powershell
uv run pytest
```

### Full Regression Test Summary
- **Collected Tests:** 183 items
- **Passed:** 181
- **Skipped:** 2 (Live CGV network opt-in tests skipped as expected)
- **Failed:** 0
- **Duration:** 18.77 seconds

### Test Breakdown by Subsystem
| Test Module | Tests | Result |
| :--- | :---: | :---: |
| `tests/test_room_mapping_schema_and_repository.py` | 5 | **PASSED** |
| `tests/test_room_registry_schema.py` | 9 | **PASSED** |
| `tests/test_room_registry_unit.py` | 17 | **PASSED** |
| `tests/test_room_repositories.py` | 1 | **PASSED** |
| `tests/test_room_services.py` | 2 | **PASSED** |
| `tests/test_room_snapshot_integration.py` | 1 | **PASSED** |
| `tests/test_room_asset_service.py` | 12 | **PASSED** |
| `tests/test_api_v1_room_assets.py` | 5 | **PASSED** |
| `tests/test_glb_validator.py` | 27 | **PASSED** |
| `tests/test_asset_storage_local.py` | 22 | **PASSED** |
| `tests/test_pricing_service.py` | 14 | **PASSED** |
| `tests/test_snapshot_service.py` | 5 | **PASSED** |
| `tests/test_snapshot_repository.py` | 1 | **PASSED** |
| `tests/test_api_v1_catalog_and_snapshots.py` | 7 | **PASSED** |
| `tests/test_cgv_normalizer.py` | 10 | **PASSED** |
| `tests/test_cgv_integration.py` | 12 (1 skip) | **PASSED** |
| `tests/test_multi_cinema_verification.py` | 19 (1 skip) | **PASSED** |
| `tests/test_database.py` | 8 | **PASSED** |
| `tests/test_foundation.py` | 6 | **PASSED** |

---

## 5. Scope Boundary Confirmation

> [!IMPORTANT]
> - **Sprint 1B.3.1 is verified and complete.**
> - **Sprint 1B.3.2 has NOT been started.**
> - All changes were verified with zero regressions. No further implementation will proceed until architecture review and approval.
