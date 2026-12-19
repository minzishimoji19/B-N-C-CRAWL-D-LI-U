# SPRINT 1B.1.2: DATABASE MODELS & ALEMBIC MIGRATION REPORT

**Module:** Room Registry & 3D Infrastructure Database Schema  
**Target:** PostgreSQL 19.0 / SQLAlchemy 2.x / Alembic  
**Date:** 2026-11-23  
**Status:** Complete  
**Final Verdict:** **ACCEPTED**  

---

## 1. Summary

- **Implementation Status:** Complete. All seven approved tables, composite foreign keys, unique constraints, check constraints, partial unique indexes, and timezone-aware timestamp columns have been implemented according to the approved Sprint 1B.1.1 v1.2 specification.
- **Acceptance Status:** **ACCEPTED**. Full test suite passed (89 passed, 2 skipped). PostgreSQL isolated-schema migration upgrade/downgrade and real constraint verification succeeded with 100% fidelity.

---

## 2. Files Created

1. **ORM Model File:**
   - [src/app/db/models/room.py](file:///C:/Users/anhsp/OneDrive/Desktop/ĐẶT%20VÉ%203D/cgv-mcp/src/app/db/models/room.py): Contains all 7 SQLAlchemy 2.x declarative ORM models (`CinemaRoomRecord`, `RoomModelRecord`, `RoomModelVersionRecord`, `RoomSeatAnchorRecord`, `RoomSeatMappingRecord`, `RoomModelPublicationRecord`, `SnapshotRoomContextRecord`).
2. **Alembic Migration:**
   - [alembic/versions/0003_create_room_registry_tables.py](file:///C:/Users/anhsp/OneDrive/Desktop/ĐẶT%20VÉ%203D/cgv-mcp/alembic/versions/0003_create_room_registry_tables.py): Migration implementing table creation in strict dependency order and complete downgrade in reverse dependency order.
3. **Test File:**
   - [tests/test_room_registry_schema.py](file:///C:/Users/anhsp/OneDrive/Desktop/ĐẶT%20VÉ%203D/cgv-mcp/tests/test_room_registry_schema.py): 9 comprehensive unit and PostgreSQL integration tests verifying metadata, composite foreign keys, partial unique indexes, check constraints, and upgrade/downgrade cycles.
4. **Report File:**
   - [docs/SPRINT_1B_1_2_DATABASE_MODELS_MIGRATION_REPORT.md](file:///C:/Users/anhsp/OneDrive/Desktop/ĐẶT%20VÉ%203D/cgv-mcp/docs/SPRINT_1B_1_2_DATABASE_MODELS_MIGRATION_REPORT.md): This report.

---

## 3. Files Modified

1. **[src/app/db/models/\_\_init\_\_.py](file:///C:/Users/anhsp/OneDrive/Desktop/ĐẶT%20VÉ%203D/cgv-mcp/src/app/db/models/__init__.py):**
   - **Reason:** Imported and re-exported all 7 new ORM records to make them discoverable by `Base.metadata` and Alembic's `env.py` (`import app.db.models`).

---

## 4. Database Schema Verification

### 4.1 `cinema_rooms`
- **Columns:**
  - `id`: `UUID(as_uuid=True)`, Primary Key, default `uuid.uuid4`
  - `cinema_id`: `VARCHAR(64)`, NOT NULL
  - `room_code`: `VARCHAR(64)`, NOT NULL
  - `display_name`: `VARCHAR(128)`, NOT NULL
  - `cgv_room_label`: `VARCHAR(128)`, NOT NULL
  - `screen_type`: `VARCHAR(32)`, NOT NULL, server_default `'STANDARD'`
  - `total_physical_seats`: `INTEGER`, nullable
  - `is_active`: `BOOLEAN`, NOT NULL, server_default `true`
  - `metadata_json`: `JSONB`, NOT NULL, server_default `'{}'::jsonb`
  - `created_at`: `TIMESTAMPTZ`, NOT NULL, server_default `now()`
  - `updated_at`: `TIMESTAMPTZ`, NOT NULL, server_default `now()`
- **Constraints:**
  - PK: `PRIMARY KEY (id)`
  - Unique: `uq_cinema_rooms_cinema_room_code (cinema_id, room_code)`
  - Unique: `uq_cinema_rooms_cinema_cgv_label (cinema_id, cgv_room_label)`
  - Check: `ck_cinema_rooms_total_seats_positive (total_physical_seats IS NULL OR total_physical_seats > 0)`
  - Check: `ck_cinema_rooms_screen_type (screen_type IN ('STANDARD', 'IMAX', '4DX', 'GOLD_CLASS', 'STARIUM', 'LAMOUR', 'PREMIUM'))`
- **Indexes:**
  - `ix_cinema_rooms_active (is_active)`

### 4.2 `room_models`
- **Columns:**
  - `id`: `UUID(as_uuid=True)`, Primary Key, default `uuid.uuid4`
  - `room_id`: `UUID(as_uuid=True)`, NOT NULL
  - `name`: `VARCHAR(128)`, NOT NULL
  - `description`: `TEXT`, nullable
  - `created_at`: `TIMESTAMPTZ`, NOT NULL, server_default `now()`
  - `updated_at`: `TIMESTAMPTZ`, NOT NULL, server_default `now()`
- **Constraints:**
  - PK: `PRIMARY KEY (id)`
  - FK: `fk_room_models_room_id (room_id) REFERENCES cinema_rooms(id) ON DELETE RESTRICT`
  - Unique: `uq_room_models_room_id (room_id)` (1:1 with `cinema_rooms`)
  - Unique: `uq_room_models_id_room (id, room_id)` (Target for composite FK)

### 4.3 `room_model_versions`
- **Columns:**
  - `id`: `UUID(as_uuid=True)`, Primary Key, default `uuid.uuid4`
  - `room_model_id`: `UUID(as_uuid=True)`, NOT NULL
  - `room_id`: `UUID(as_uuid=True)`, NOT NULL
  - `version_number`: `INTEGER`, NOT NULL
  - `status`: `VARCHAR(32)`, NOT NULL, server_default `'DRAFT'`
  - `asset_uri`: `VARCHAR(512)`, NOT NULL
  - `asset_format`: `VARCHAR(16)`, NOT NULL, server_default `'GLB'`
  - `asset_file_size_bytes`: `BIGINT`, NOT NULL
  - `asset_sha256`: `VARCHAR(64)`, NOT NULL
  - `coordinate_system`: `JSONB`, NOT NULL
  - `geometry_metadata_json`: `JSONB`, NOT NULL, server_default `'{}'::jsonb`
  - `created_at`: `TIMESTAMPTZ`, NOT NULL, server_default `now()`
  - `validated_at`: `TIMESTAMPTZ`, nullable
- **Constraints:**
  - PK: `PRIMARY KEY (id)`
  - Composite FK: `fk_room_model_versions_model_room (room_model_id, room_id) REFERENCES room_models(id, room_id) ON DELETE RESTRICT`
  - Unique: `uq_room_model_versions_model_version (room_model_id, version_number)`
  - Unique: `uq_room_model_versions_id_room (id, room_id)` (Target for publication composite FK)
  - Check: `ck_room_model_versions_version_positive (version_number >= 1)`
  - Check: `ck_room_model_versions_file_size_positive (asset_file_size_bytes > 0)`
  - Check: `ck_room_model_versions_format (asset_format = 'GLB')`
  - Check: `ck_room_model_versions_status (status IN ('DRAFT', 'VALIDATED', 'REJECTED', 'DEPRECATED'))`
  - Check: `ck_room_model_versions_validated_timestamp (((status IN ('VALIDATED', 'DEPRECATED') AND validated_at IS NOT NULL) OR (status IN ('DRAFT', 'REJECTED') AND validated_at IS NULL)))`
- **Indexes:**
  - `ix_room_model_versions_status (status)`

### 4.4 `room_seat_anchors`
- **Columns:**
  - `id`: `UUID(as_uuid=True)`, Primary Key, default `uuid.uuid4`
  - `model_version_id`: `UUID(as_uuid=True)`, NOT NULL
  - `anchor_key`: `VARCHAR(64)`, NOT NULL
  - `row_label`: `VARCHAR(16)`, NOT NULL
  - `seat_label`: `VARCHAR(16)`, NOT NULL
  - `position_x`: `DOUBLE PRECISION`, NOT NULL
  - `position_y`: `DOUBLE PRECISION`, NOT NULL
  - `position_z`: `DOUBLE PRECISION`, NOT NULL
  - `rotation_quaternion_x`: `DOUBLE PRECISION`, NOT NULL, server_default `0.0`
  - `rotation_quaternion_y`: `DOUBLE PRECISION`, NOT NULL, server_default `0.0`
  - `rotation_quaternion_z`: `DOUBLE PRECISION`, NOT NULL, server_default `0.0`
  - `rotation_quaternion_w`: `DOUBLE PRECISION`, NOT NULL, server_default `1.0`
  - `seat_type_hint`: `VARCHAR(32)`, NOT NULL, server_default `'STANDARD'`
  - `is_active`: `BOOLEAN`, NOT NULL, server_default `true`
  - `metadata_json`: `JSONB`, nullable
  - `created_at`: `TIMESTAMPTZ`, NOT NULL, server_default `now()`
- **Constraints:**
  - PK: `PRIMARY KEY (id)`
  - FK: `fk_room_seat_anchors_model_version_id (model_version_id) REFERENCES room_model_versions(id) ON DELETE RESTRICT`
  - Unique: `uq_room_seat_anchors_id_version (id, model_version_id)` (Target for mapping composite FK)
  - Unique: `uq_room_seat_anchors_version_key (model_version_id, anchor_key)`
  - Unique: `uq_room_seat_anchors_version_row_seat (model_version_id, row_label, seat_label)`
  - Check: `ck_room_seat_anchors_seat_type_hint (seat_type_hint IN ('STANDARD', 'VIP', 'SWEET_BOX', 'UNKNOWN'))`
  - Check: `ck_room_seat_anchors_quaternion_normalized ((rotation_quaternion_x^2 + rotation_quaternion_y^2 + rotation_quaternion_z^2 + rotation_quaternion_w^2) BETWEEN 0.98 AND 1.02)`
- **Indexes:**
  - `ix_room_seat_anchors_version_active (model_version_id, is_active)`

### 4.5 `room_seat_mappings`
- **Columns:**
  - `id`: `UUID(as_uuid=True)`, Primary Key, default `uuid.uuid4`
  - `model_version_id`: `UUID(as_uuid=True)`, NOT NULL
  - `anchor_id`: `UUID(as_uuid=True)`, NOT NULL
  - `cgv_areacode`: `VARCHAR(64)`, NOT NULL
  - `cgv_row_label`: `VARCHAR(16)`, NOT NULL
  - `cgv_seat_number`: `VARCHAR(16)`, NOT NULL
  - `couple_code`: `VARCHAR(32)`, nullable
  - `mapping_confidence`: `VARCHAR(32)`, NOT NULL, server_default `'VERIFIED'`
  - `created_at`: `TIMESTAMPTZ`, NOT NULL, server_default `now()`
- **Constraints:**
  - PK: `PRIMARY KEY (id)`
  - FK: `fk_room_seat_mappings_model_version_id (model_version_id) REFERENCES room_model_versions(id) ON DELETE RESTRICT`
  - Composite FK: `fk_room_seat_mappings_anchor_version (anchor_id, model_version_id) REFERENCES room_seat_anchors(id, model_version_id) ON DELETE RESTRICT`
  - Unique: `uq_room_seat_mappings_version_anchor (model_version_id, anchor_id)`
  - Unique: `uq_room_seat_mappings_version_areacode (model_version_id, cgv_areacode)`
  - Check: `ck_room_seat_mappings_confidence (mapping_confidence IN ('VERIFIED', 'MANUAL', 'CANDIDATE'))`
- **Indexes:**
  - `ix_room_seat_mappings_areacode (cgv_areacode)`
  - Partial Index: `ix_room_seat_mappings_couple_code (model_version_id, couple_code) WHERE couple_code IS NOT NULL`

### 4.6 `room_model_publications`
- **Columns:**
  - `id`: `UUID(as_uuid=True)`, Primary Key, default `uuid.uuid4`
  - `room_id`: `UUID(as_uuid=True)`, NOT NULL
  - `model_version_id`: `UUID(as_uuid=True)`, NOT NULL
  - `is_current`: `BOOLEAN`, NOT NULL, server_default `true`
  - `published_by`: `VARCHAR(128)`, NOT NULL
  - `publication_reason`: `VARCHAR(256)`, NOT NULL
  - `validation_summary_json`: `JSONB`, NOT NULL
  - `effective_from`: `TIMESTAMPTZ`, NOT NULL, server_default `now()`
  - `effective_to`: `TIMESTAMPTZ`, nullable
  - `created_at`: `TIMESTAMPTZ`, NOT NULL, server_default `now()`
- **Constraints:**
  - PK: `PRIMARY KEY (id)`
  - FK: `fk_room_model_publications_room_id (room_id) REFERENCES cinema_rooms(id) ON DELETE RESTRICT`
  - Composite FK: `fk_room_model_publications_version_room (model_version_id, room_id) REFERENCES room_model_versions(id, room_id) ON DELETE RESTRICT`
  - Check: `ck_room_model_publications_current_status (((is_current = true AND effective_to IS NULL) OR (is_current = false AND effective_to IS NOT NULL)))`
  - Check: `ck_room_model_publications_effective_dates (effective_to IS NULL OR effective_to >= effective_from)`
- **Indexes:**
  - Partial Unique Index: `ix_room_model_publications_single_current (room_id) WHERE is_current = true`
  - `ix_room_model_publications_version_room (model_version_id, room_id)`
  - `ix_room_model_publications_room_effective (room_id, effective_from)`

### 4.7 `snapshot_room_contexts`
- **Columns:**
  - `id`: `UUID(as_uuid=True)`, Primary Key, default `uuid.uuid4`
  - `source_snapshot_id`: `UUID(as_uuid=True)`, NOT NULL
  - `cinema_id`: `VARCHAR(64)`, NOT NULL
  - `session_id`: `VARCHAR(64)`, NOT NULL
  - `show_date`: `VARCHAR(32)`, NOT NULL
  - `cgv_room_label`: `VARCHAR(128)`, nullable
  - `resolved_room_id`: `UUID(as_uuid=True)`, nullable
  - `resolved_model_version_id`: `UUID(as_uuid=True)`, nullable
  - `publication_id`: `UUID(as_uuid=True)`, nullable
  - `resolution_status`: `VARCHAR(32)`, NOT NULL, server_default `'UNRESOLVED'`
  - `created_at`: `TIMESTAMPTZ`, NOT NULL, server_default `now()`
- **Constraints:**
  - PK: `PRIMARY KEY (id)`
  - FK: `fk_snapshot_room_contexts_source_snapshot_id (source_snapshot_id) REFERENCES cgv_source_snapshots(id) ON DELETE RESTRICT`
  - FK: `fk_snapshot_room_contexts_resolved_room_id (resolved_room_id) REFERENCES cinema_rooms(id) ON DELETE RESTRICT`
  - FK: `fk_snapshot_room_contexts_model_version_id (resolved_model_version_id) REFERENCES room_model_versions(id) ON DELETE RESTRICT`
  - FK: `fk_snapshot_room_contexts_publication_id (publication_id) REFERENCES room_model_publications(id) ON DELETE RESTRICT`
  - Unique: `uq_snapshot_room_contexts_snapshot_id (source_snapshot_id)` (1:1 with source snapshots)
  - Check: `ck_snapshot_room_contexts_status (resolution_status IN ('RESOLVED', 'UNRESOLVED', 'AMBIGUOUS', 'UNREGISTERED'))`
  - Check: `ck_snapshot_room_contexts_resolution_consistency (((resolution_status = 'RESOLVED' AND resolved_room_id IS NOT NULL AND cgv_room_label IS NOT NULL) OR (resolution_status != 'RESOLVED' AND resolved_room_id IS NULL AND resolved_model_version_id IS NULL AND publication_id IS NULL)))`
  - Check: `ck_snapshot_room_contexts_model_binding (publication_id IS NULL OR (resolved_model_version_id IS NOT NULL AND resolved_room_id IS NOT NULL))`
- **Indexes:**
  - `ix_snapshot_room_contexts_showtime (cinema_id, session_id, show_date)`
  - Partial Index: `ix_snapshot_room_contexts_resolved_room (resolved_room_id) WHERE resolved_room_id IS NOT NULL`

---

## 5. Migration Verification

- **Previous Alembic Revision:** `0002_create_snapshot_tables`
- **New Alembic Revision:** `0003_create_room_registry_tables`
- **Upgrade Verification:** Executed `uv run alembic upgrade head` against local PostgreSQL:
  ```
  INFO  [alembic.runtime.migration] Running upgrade 0002_create_snapshot_tables -> 0003_create_room_registry_tables, create room registry and 3d model metadata tables
  ```
  `alembic current` confirms: `0003_create_room_registry_tables (head)`.
- **Downgrade Verification:** Automated test in `tests/test_room_registry_schema.py` verified downgrade to `0002_create_snapshot_tables`. All 7 new tables were dropped cleanly. Sprint 1A snapshot tables (`cgv_source_snapshots`, `pricing_snapshots`, `pricing_configs`) remained completely intact.
- **Re-Upgrade Verification:** Re-upgrade to `head` in isolated schema succeeded cleanly without collisions.

---

## 6. Test Results

- **New Tests Executed:** 9 tests in `tests/test_room_registry_schema.py`:
  1. `test_all_seven_tables_present_in_sqlalchemy_metadata`: PASSED
  2. `test_cinema_rooms_metadata`: PASSED
  3. `test_room_models_metadata`: PASSED
  4. `test_room_model_versions_metadata`: PASSED
  5. `test_room_seat_anchors_metadata`: PASSED
  6. `test_room_seat_mappings_metadata`: PASSED
  7. `test_room_model_publications_metadata`: PASSED
  8. `test_snapshot_room_contexts_metadata`: PASSED
  9. `test_migration_0003_upgrade_downgrade_and_database_invariants`: PASSED
- **PostgreSQL-Specific Invariants Verified in Real Database:**
  - Composite FK `fk_room_seat_mappings_anchor_version`: Foreign key violation raised when mapping references an anchor belonging to a different version.
  - Composite FK `fk_room_model_publications_version_room`: Foreign key violation raised when publishing a model version belonging to Room 1 for Room 2.
  - Partial Unique Index `ix_room_model_publications_single_current`: Unique violation raised when inserting a second active publication for the same room. Multiple historical publications (`is_current = false`) succeeded.
  - Publication Date Check Constraints: `is_current = true` with non-null `effective_to` rejected.
  - Version Lifecycle Check Constraints: `DRAFT` with non-null `validated_at` rejected. `VALIDATED` with null `validated_at` rejected.
  - Quaternion Normalization Check Constraint: Non-unit quaternion (`length^2 = 4.0`) rejected. Unit quaternion accepted.
  - Snapshot Room Context Invariants: `RESOLVED` status without room ID rejected. `UNRESOLVED` status with room ID rejected.
  - Snapshot Room Context `ON DELETE RESTRICT`: Attempting to delete a `cinema_rooms` record referenced by `snapshot_room_contexts` raised `ForeignKeyViolation` (RestrictViolationError).
- **Full Regression Suite Results:**
  - Total Tests: **91**
  - Passed: **89**
  - Skipped: **2** (Opt-in live CGV network smoke tests)
  - Failed: **0**

---

## 7. Invariant Verification

| Invariant | Enforcement Level | Status |
|:---|:---:|:---:|
| **Composite FK Anchor Version Isolation** | Database Engine | Verified by PostgreSQL in test suite |
| **Composite FK Publication Room Isolation** | Database Engine | Verified by PostgreSQL in test suite |
| **At Most One Active Publication per Room** | Database Engine (Partial Unique Index) | Verified by PostgreSQL in test suite |
| **Active Publication Expiration Nullability** | Database Engine (Check Constraint) | Verified by PostgreSQL in test suite |
| **Version Lifecycle Timestamp Consistency** | Database Engine (Check Constraint) | Verified by PostgreSQL in test suite |
| **Non-Null Asset Invariant on Versions** | Database Engine (Not Null + Check) | Verified in DDL and Metadata |
| **Quaternion Normalization (0.98–1.02)** | Database Engine (Check Constraint) | Verified by PostgreSQL in test suite |
| **Snapshot Room Context Historical Immutability** | Database Engine (`ON DELETE RESTRICT`) | Verified by PostgreSQL in test suite |
| **Snapshot Room Context 1:1 Binding** | Database Engine (Unique Constraint) | Verified in DDL and Metadata |
| **Immutability of VALIDATED Versions** | Application Level (`RoomService`) | **Deferred to Sprint 1B.1.3** |
| **Publication Eligibility (VALIDATED only)** | Application Level (`RoomService`) | **Deferred to Sprint 1B.1.3** |
| **Publication Concurrency Row Lock** | Application Level (`RoomService`) | **Deferred to Sprint 1B.1.3** |
| **Zero CGV Calls on GET Snapshots** | Application Level (`RoomResolutionService`) | **Deferred to Sprint 1B.1.3** |

---

## 8. Known Limitations

1. **Direct Database Write Immutability:** In accordance with the approved Sprint 1B.1.1 v1.2 specification, the database itself does not contain trigger functions to block direct SQL updates on validated versions; immutability is strictly enforced at the application/service layer starting in Sprint 1B.1.3.
2. **Room Resolution Service Integration:** The ORM models and tables are fully established, but runtime population of `snapshot_room_contexts` and 3D anchor enrichment will be wired into `SnapshotService` and `RoomResolutionService` in Sprint 1B.1.3.

---

## 9. Final Verdict

**ACCEPTED**

All seven tables, composite foreign keys, partial unique indexes, check constraints, Alembic migration, and full regression tests have been implemented and verified against PostgreSQL 19.0.
