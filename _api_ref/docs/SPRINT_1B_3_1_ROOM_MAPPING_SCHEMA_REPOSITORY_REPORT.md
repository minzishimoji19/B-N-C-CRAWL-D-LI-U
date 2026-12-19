# SPRINT 1B.3.1 — CGV ROOM MAPPING SCHEMA & REPOSITORY IMPLEMENTATION REPORT

**Version:** 1.0  
**Status:** Completed & Verified  
**Date:** 2026-11-23  
**Alembic Head:** `0004_create_cgv_room_mappings_table`  
**Test Suite Result:** 181 passed, 2 skipped, 0 failed  

---

## 1. Executive Summary

In Sprint 1B.3.1, the persistence layer for upstream CGV room label mappings was successfully introduced. This subsystem decouples internal physical cinema rooms (`cinema_rooms`) from volatile, changing, and inconsistent upstream CGV text labels (`session.room`).

Key accomplishments:
- Created the `cgv_room_mappings` table with composite referential integrity (`(room_id, cinema_id) REFERENCES cinema_rooms(id, cinema_id)`).
- Established the partial active unique index `uq_cgv_room_mappings_active_label` on `(cinema_id, normalized_cgv_room_label) WHERE status = 'ACTIVE'`.
- Implemented Alembic migration `0004_create_cgv_room_mappings_table` with safe, deterministic legacy backfill and collision detection marking colliding records as `CONFLICT`.
- Added domain enums (`RoomMappingType`, `RoomMappingStatus`) and immutable domain model (`CGVRoomMapping`).
- Implemented `RoomMappingRepository` enforcing caller-owned database transaction boundaries and cinema-scoped lookups.
- Verified all schema and repository invariants with isolated PostgreSQL schema tests, achieving 100% test pass rate.

---

## 2. Files Created and Modified

| File | Status | Description |
| :--- | :--- | :--- |
| `src/app/services/rooms/models.py` | **Modified** | Added `RoomMappingType`, `RoomMappingStatus` enums and immutable `CGVRoomMapping` Pydantic model (`frozen=True`). |
| `src/app/db/models/room.py` | **Modified** | Added `UniqueConstraint("id", "cinema_id")` and `mappings` relationship to `CinemaRoomRecord`; added `CGVRoomMappingRecord`. |
| `src/app/db/models/__init__.py` | **Modified** | Exported `CGVRoomMappingRecord`. |
| `alembic/versions/0004_create_cgv_room_mappings_table.py` | **Created** | Alembic migration 0004 creating table, indices, constraints, and backfill. |
| `src/app/repositories/room_mapping_repository.py` | **Created** | Implemented `RoomMappingRepository` with CRUD and query operations. |
| `src/app/repositories/__init__.py` | **Modified** | Exported `RoomMappingRepository`. |
| `tests/test_room_mapping_schema_and_repository.py` | **Created** | Comprehensive unit and PostgreSQL integration test suite covering schema, constraints, composite FK, partial index, collision handling, and repository methods. |
| `docs/SPRINT_1B_3_1_ROOM_MAPPING_SCHEMA_REPOSITORY_REPORT.md` | **Created** | This sprint implementation report. |

---

## 3. ORM Schema and Relational Constraints

### 3.1 `CGVRoomMappingRecord` Table Definition (`cgv_room_mappings`)

```python
class CGVRoomMappingRecord(Base):
    __tablename__ = "cgv_room_mappings"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    cinema_id: Mapped[str] = mapped_column(String(64), nullable=False)
    raw_cgv_room_label: Mapped[str] = mapped_column(String(128), nullable=False)
    normalized_cgv_room_label: Mapped[str] = mapped_column(String(128), nullable=False)
    room_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    mapping_type: Mapped[str] = mapped_column(String(32), nullable=False, default="EXACT_AUTO")
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="ACTIVE")
    confidence_score: Mapped[float] = mapped_column(Double, nullable=False, default=1.0)
    verified_by: Mapped[str | None] = mapped_column(String(128), nullable=True)
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=lambda: datetime.now(timezone.utc))

    room: Mapped["CinemaRoomRecord"] = relationship(
        "CinemaRoomRecord",
        back_populates="mappings",
        foreign_keys="[CGVRoomMappingRecord.room_id, CGVRoomMappingRecord.cinema_id]",
    )
```

### 3.2 Constraints and Indices
1. **Composite Foreign Key:**
   `FOREIGN KEY (room_id, cinema_id) REFERENCES cinema_rooms(id, cinema_id) ON DELETE RESTRICT`
   Guarantees that a mapping's `cinema_id` can never diverge from its target room.
2. **Composite Target Unique Constraint on `cinema_rooms`:**
   `uq_cinema_rooms_id_cinema_id` on `cinema_rooms(id, cinema_id)` added in migration 0004.
3. **Allowed Mapping Types Check Constraint:**
   `mapping_type IN ('EXACT_AUTO', 'MANUAL_VERIFIED', 'ALIAS', 'SYSTEM_MIGRATED')`
4. **Allowed Statuses Check Constraint:**
   `status IN ('ACTIVE', 'CONFLICT', 'DEPRECATED', 'SUSPENDED')`
5. **Confidence Score Check Constraint:**
   `confidence_score >= 0.0 AND confidence_score <= 1.0`
6. **Partial Active Unique Index:**
   `CREATE UNIQUE INDEX uq_cgv_room_mappings_active_label ON cgv_room_mappings (cinema_id, normalized_cgv_room_label) WHERE status = 'ACTIVE'`
   Ensures no two active mappings claim the same normalized label within a single cinema.
7. **Lookup Indices:**
   - `ix_cgv_room_mappings_room_id` on `(room_id)`
   - `ix_cgv_room_mappings_cinema_status` on `(cinema_id, status)`

---

## 4. Migration Design and Collision-Safe Backfill

Migration `0004_create_cgv_room_mappings_table` executes the following sequence:

1. **Widen Version Table Column:**
   `op.alter_column("alembic_version", "version_num", type_=sa.String(64))` to accommodate migration IDs $> 32$ characters.
2. **Add Composite Unique Constraint:**
   `uq_cinema_rooms_id_cinema_id` on `cinema_rooms(id, cinema_id)`.
3. **Create `cgv_room_mappings` Table:**
   Includes all columns, check constraints, and composite foreign key.
4. **Execute Deterministic Backfill Query:**
   Uses a SQL window function `COUNT(*) OVER (PARTITION BY cinema_id, regexp_replace(lower(trim(cgv_room_label)), '\s+', ' ', 'g'))` across all rows in `cinema_rooms`.
   - If `collision_count > 1`: Row is assigned `status = 'CONFLICT'`, `confidence_score = 0.5`, and explanatory notes.
   - If `collision_count = 1`: Row is assigned `status = 'ACTIVE'`, `confidence_score = 1.0`.
   - Raw labels are preserved verbatim (`raw_cgv_room_label = cinema_rooms.cgv_room_label`).
5. **Create Indices:**
   Creates `uq_cgv_room_mappings_active_label` (where `status = 'ACTIVE'`), `ix_cgv_room_mappings_room_id`, and `ix_cgv_room_mappings_cinema_status`.
6. **Downgrade Safety:**
   Drops indices, drops `cgv_room_mappings`, and drops `uq_cinema_rooms_id_cinema_id`. Leaves existing room registry tables and data completely intact.

---

## 5. Collision Handling Evidence

The collision handling behavior was verified in `test_migration_backfill_collision_detection`:
- **Scenario:**
  - Room 1 (Cinema 001): `"Cinema 1"`
  - Room 2 (Cinema 001): `"  Cinema   1  "` (Distinct raw string, but identical normalized token)
  - Room 3 (Cinema 001): `"Cinema 3"` (Unique in Cinema 001)
  - Room 4 (Cinema 002): `"Cinema 1"` (Same label in Cinema 002; cross-cinema collision does NOT occur)
- **Results:**
  - Room 1 and Room 2 in Cinema 001 were both backfilled with `status = 'CONFLICT'` and `confidence_score = 0.5`.
  - Room 3 in Cinema 001 was backfilled with `status = 'ACTIVE'` and `confidence_score = 1.0`.
  - Room 4 in Cinema 002 was backfilled with `status = 'ACTIVE'` and `confidence_score = 1.0`.
  - The partial unique index `uq_cgv_room_mappings_active_label` remained valid and unviolated.
  - Zero rows were discarded; all raw labels were preserved.

---

## 6. Repository Interface and Transaction Semantics

`RoomMappingRepository` implements data access with strict transaction safety:
- **`create_mapping(...)`**: Flushes new `CGVRoomMappingRecord` without committing.
- **`get_by_id(session, mapping_id)`**: Retrieves by UUID.
- **`list_by_cinema(session, *, cinema_id, status=None)`**: Lists cinema-scoped mappings.
- **`find_active_by_normalized_label(session, *, cinema_id, normalized_label)`**: Finds active mappings for a label within a cinema.
- **`get_active_by_normalized_label(session, *, cinema_id, normalized_label)`**: Returns the active mapping or `None`.
- **`find_by_room_id(session, *, room_id)`**: Finds all mappings associated with a physical room.
- **`deprecate_mapping(session, *, mapping_id, notes=None)`**: Sets status to `DEPRECATED` and updates timestamp without mutating snapshots.
- **`update_status(session, *, mapping_id, status, ...)`**: Updates status, confidence, and audit notes.

### Transaction Invariant Verification
In `test_room_mapping_repository_operations`, an uncommitted record was rolled back via `await session.rollback()`. A subsequent query in a fresh session verified the record did not exist, proving the repository adheres to caller-owned transaction boundaries.

---

## 7. Exact Test Commands and Results

### Command 1: Specific Schema & Repository Test Suite
```powershell
uv run pytest tests/test_room_mapping_schema_and_repository.py
```
**Output:**
```
============================= test session starts =============================
platform win32 -- Python 3.13.18, pytest-9.2.0, pluggy-1.7.0
rootdir: C:\Users\anhsp\OneDrive\Desktop\ĐẶT VÉ 3D\cgv-mcp
configfile: pyproject.toml
plugins: anyio-4.8.0, asyncio-1.5.0
collected 5 items

tests\test_room_mapping_schema_and_repository.py .....                   [100%]

============================== 5 passed in 3.84s ==============================
```

### Command 2: Full Project Regression Test Suite
```powershell
uv run pytest
```
**Output:**
```
============================= test session starts =============================
platform win32 -- Python 3.13.18, pytest-9.2.0, pluggy-1.7.0
rootdir: C:\Users\anhsp\OneDrive\Desktop\ĐẶT VÉ 3D\cgv-mcp
configfile: pyproject.toml
testpaths: tests
plugins: anyio-4.8.0, asyncio-1.5.0
collected 183 items

tests\test_api_v1_catalog_and_snapshots.py .......                       [  3%]
tests\test_api_v1_room_assets.py .....                                   [  6%]
tests\test_asset_storage_local.py ......................                 [ 18%]
tests\test_cgv_integration.py ...........s                               [ 25%]
tests\test_cgv_normalizer.py ..........                                  [ 30%]
tests\test_database.py ........                                          [ 34%]
tests\test_foundation.py ......                                          [ 38%]
tests\test_glb_validator.py ...........................                  [ 53%]
tests\test_multi_cinema_verification.py ..................s              [ 63%]
tests\test_pricing_service.py ..............                             [ 71%]
tests\test_room_asset_service.py ............                            [ 77%]
tests\test_room_mapping_schema_and_repository.py .....                   [ 80%]
tests\test_room_registry_schema.py .........                             [ 85%]
tests\test_room_registry_unit.py .................                       [ 94%]
tests\test_room_repositories.py .                                        [ 95%]
tests\test_room_services.py ..                                           [ 96%]
tests\test_room_snapshot_integration.py .                                [ 96%]
tests\test_snapshot_repository.py .                                      [ 97%]
tests\test_snapshot_service.py .....                                     [100%]

================= 181 passed, 2 skipped, 1 warning in 22.87s ==================
```

---

## 8. Alembic Current Head Verification

```powershell
uv run alembic heads
```
**Output:**
```
0004_create_cgv_room_mappings_table (head)
```

---

## 9. Historical Integrity Confirmation

- **No existing historical data was rewritten:** All existing tables (`cinema_rooms`, `room_models`, `room_model_versions`, `room_seat_anchors`, `room_seat_mappings`, `room_model_publications`, `snapshot_room_contexts`, `cgv_source_snapshots`, `pricing_snapshots`, `pricing_configs`) remain intact.
- **Foreign Key Invariant:** All references to `cinema_rooms` retain `ON DELETE RESTRICT`.
- **Snapshot Immutability:** Historical room bindings in `snapshot_room_contexts` are completely untouched.

---

## 10. Known Limitations

1. **Migration-Local Normalization:** Migration 0004 uses a conservative whitespace-collapsing and lowercase routine `regexp_replace(lower(trim(cgv_room_label)), '\s+', ' ', 'g')`. Full Unicode-aware Vietnamese prefix normalization (e.g., mapping `"Phòng 01"` and `"Cinema 1"` to `room-num-1`) will be implemented in Sprint 1B.3.2.
2. **Administrative Mapping UI / API:** Creation and management of mappings are currently accessible via repository and direct database operations; public admin HTTP endpoints will be added in Sprint 1B.3.4.

---

## 11. Sprint Completion Declaration

> [!IMPORTANT]
> **Sprint 1B.3.1 is 100% complete.**  
> - **Sprint 1B.3.2 (Normalization Engine & Resolution Service Enhancement) has NOT been started.**  
> - Awaiting architecture review and approval before proceeding to Sprint 1B.3.2.
