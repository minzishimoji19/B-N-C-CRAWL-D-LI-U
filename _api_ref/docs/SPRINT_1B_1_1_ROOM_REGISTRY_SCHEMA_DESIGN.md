# SPRINT 1B.1.1 — ROOM REGISTRY ARCHITECTURE & DATABASE SCHEMA DESIGN

**Document Version:** 1.2 (Final Architecture, Database Integrity & Snapshot Invariant Specification)  
**Status:** Approved Architecture & Database Schema Design  
**Module:** `src/app/services/rooms/` & `src/app/db/models/room.py`  
**Author:** Senior Python Backend Engineer & 3D Systems Architect  
**Date:** 2026-11-23  

---

## Document Revision History

| Version | Date | Author | Description of Changes |
|:---:|:---:|:---|:---|
| **1.0** | 2026-11-23 | Backend / 3D Team | Initial architecture and schema design. |
| **1.1** | 2026-11-23 | Backend / 3D Team | Enforced composite foreign keys (`room_seat_mappings`, `room_model_publications`), publication check constraints, timezone-safe `now()` defaults, GLB-only MVP constraint, and decoupled room resolution concept. |
| **1.2** | 2026-11-23 | Backend / 3D Team | **Final Architecture & Sprint 1A Invariant Preservation Revision:**<br>1. **Strict Sprint 1A.7 GET Snapshot Invariant:** Eliminated network calls from GET snapshot flows. Added dedicated `snapshot_room_contexts` table (FK to `cgv_source_snapshots.id`) storing persisted resolution state (`cgv_room_label`, `resolved_room_id`, `resolution_status`). GET endpoints read persisted context only; missing context cleanly triggers 2D fallback.<br>2. **Resolved Version Lifecycle Contradiction:** Refined state machine (`DRAFT` $\to$ `VALIDATED` $\to$ `DEPRECATED`; `DRAFT` $\to$ `REJECTED`). Corrected check constraint so `validated_at IS NOT NULL` applies to `VALIDATED` and `DEPRECATED`, while `validated_at IS NULL` applies to `DRAFT` and `REJECTED`. Only `VALIDATED` versions are eligible for publication.<br>3. **Explicit Immutability Enforcement Strategy:** Selected and documented **Option B (Application-enforced immutability via RoomService and repository)** for MVP, specifying transactional state-locking and mutation rejection tests.<br>4. **Deterministic Room Label Normalization:** Defined exact algorithm (whitespace trimming, internal whitespace collapsing, Unicode case-folding) and ambiguity handling (0 matches $\to$ `UNRESOLVED`, $>1$ matches $\to$ `AMBIGUOUS`, 1 match $\to$ `RESOLVED`).<br>5. **Publication Integrity & Concurrency:** Clarified that partial unique index enforces *at most one* current publication per room (zero publications is standard for 2D fallback). Defined pessimistic locking workflow (`SELECT ... FOR UPDATE`) to prevent concurrent publication replacement races.<br>6. **Comprehensive Architectural Invariant Summary:** Added Section 13 detailing database-enforced invariants, application-enforced invariants, fallback conditions, and remaining limitations. |

---

## 1. Executive Summary & Existing Architecture Inspection Findings

The CGV 3D Booking Assistance Platform is an independent booking assistance service consuming read-only data from CGV's mobile API. It is **not** an official CGV website or booking platform.

In Sprint 1A, backend foundations, PostgreSQL + SQLAlchemy async infrastructure, CGV integration, seat-map normalization, dynamic pricing, and immutable snapshot persistence were implemented and verified.

### 1.1 Codebase Inspection Findings

| Architecture Layer | Existing Implementation | Verified Findings & Invariants |
|:---|:---|:---|
| **SQLAlchemy 2.x Declarative Base** | [src/app/db/base.py](file:///C:/Users/anhsp/OneDrive/Desktop/ĐẶT%20VÉ%203D/cgv-mcp/src/app/db/base.py) | `class Base(DeclarativeBase): pass`. Table names use plural `snake_case` (`pricing_configs`, `cgv_source_snapshots`, `pricing_snapshots`). |
| **Primary Keys & Types** | [src/app/db/models/snapshot.py](file:///C:/Users/anhsp/OneDrive/Desktop/ĐẶT%20VÉ%203D/cgv-mcp/src/app/db/models/snapshot.py) | `UUID(as_uuid=True)` with `default=uuid.uuid4` for domain entities. `Integer` autoincrement only for sequence tables. |
| **Timestamps & Timezones** | [src/app/db/models/snapshot.py](file:///C:/Users/anhsp/OneDrive/Desktop/ĐẶT%20VÉ%203D/cgv-mcp/src/app/db/models/snapshot.py) | Columns use `DateTime(timezone=True)`. Application defaults use `lambda: datetime.now(timezone.utc)`. Database server defaults use standard `now()`. |
| **JSON Storage** | [src/app/db/models/snapshot.py](file:///C:/Users/anhsp/OneDrive/Desktop/ĐẶT%20VÉ%203D/cgv-mcp/src/app/db/models/snapshot.py) | PostgreSQL `JSONB` for unstructured or variable payloads (`source_payload_json`, `diagnostics_json`, `pricing_result_json`). |
| **Partial Unique Indexes** | [src/app/db/models/pricing.py](file:///C:/Users/anhsp/OneDrive/Desktop/ĐẶT%20VÉ%203D/cgv-mcp/src/app/db/models/pricing.py) | Single-active invariants enforced at the database level via `postgresql_where=text("is_active = true")`. |
| **Repository & Service Pattern** | [src/app/services/snapshots/](file:///C:/Users/anhsp/OneDrive/Desktop/ĐẶT%20VÉ%203D/cgv-mcp/src/app/services/snapshots/) | Clear separation: Repository handles ORM queries; Service orchestrates domain logic; Network calls occur strictly outside DB transactions. |
| **Domain Immutability** | [src/app/services/snapshots/models.py](file:///C:/Users/anhsp/OneDrive/Desktop/ĐẶT%20VÉ%203D/cgv-mcp/src/app/services/snapshots/models.py) | Frozen Pydantic models (`ConfigDict(frozen=True)`). Deep immutability enforced defensively with immutable tuples/frozen mappings. |
| **GET Snapshot Invariant** | [src/app/api/routes/seatmap_snapshots.py](file:///C:/Users/anhsp/OneDrive/Desktop/ĐẶT%20VÉ%203D/cgv-mcp/src/app/api/routes/seatmap_snapshots.py) | Established in Sprint 1A.7: **GET snapshot endpoints must NEVER call upstream CGV.** Snapshots are read exclusively from PostgreSQL storage. |
| **Upstream CGV Showtime Semantics** | [src/cgv_mcp/models.py](file:///C:/Users/anhsp/OneDrive/Desktop/ĐẶT%20VÉ%203D/cgv-mcp/src/cgv_mcp/models.py) | Upstream CGV `Session` objects provide `room: str` ("Cinema 1", "Cinema 3") and `theater: str` ("2D", "IMAX"). CGV **never exposes a permanent room ID**. `SeatMapResponse` does not reference rooms, only `(cinema_id, session_id, date)`. |
| **Seat Identity Nuances** | [src/app/integrations/cgv/normalizer.py](file:///C:/Users/anhsp/OneDrive/Desktop/ĐẶT%20VÉ%203D/cgv-mcp/src/app/integrations/cgv/normalizer.py) | CGV `Seat.id` repeats across rows and is not globally unique. `areacode` is the persistent physical seat identifier. Placeholders (`row=""`, `col=""`) represent spatial walkaways/voids. Sweet Box seats have `combo == 2`, `couple_code`, and distinct per-seat `areacode`s. |

---

## 2. Product Architecture: Hybrid Digital Twin Approach

The platform operates on a **Hybrid Digital Twin** model:

```
+-----------------------------------------------------------------------------------+
|                              SHARED 3D RENDERER                                   |
|   (Single WebGL / Three.js client engine rendering custom GLB room geometry)     |
+-----------------------------------------------------------------------------------+
                                    |
            +-----------------------+-----------------------+
            |                                               |
            v                                               v
+-------------------------------+               +-------------------------------+
|     STATIC ROOM GEOMETRY      |               |     DYNAMIC RUNTIME DATA      |
|  (Source of Truth: Our DB)    |               |    (Source of Truth: CGV)     |
+-------------------------------+               +-------------------------------+
| * Physical Cinema Room        |               | * Upstream Cinema & Movies    |
| * Room Model & Versions       |               | * Dynamic Showtimes/Sessions  |
| * GLB Asset URI & Checksum    |               | * Seat Status (AVAILABLE/SOLD)|
| * Seat Anchors (X, Y, Z, Q)   |               | * Upstream Original Price     |
| * CGV areacode -> Anchor Map  |               | * Calculated Selling Price    |
+-------------------------------+               +-------------------------------+
            |                                               |
            +-----------------------+-----------------------+
                                    |
                                    v
            +-----------------------------------------------+
            |      RUNTIME 3D SEAT MATRIX RESOLUTION        |
            | (Anchor position + Live availability + Price) |
            +-----------------------------------------------+
```

1. **One Shared 3D Renderer:** A unified client-side Three.js/React Three Fiber engine serves all auditoriums.
2. **Independent 3D Assets:** Each physical screening room has its own independent GLB asset storing walls, floor slopes, stage, and screen mesh.
3. **Seat Anchors:** Discrete spatial transformation anchors (translation $X, Y, Z$ and quaternion orientation $Q_x, Q_y, Q_z, Q_w$) placed at every physical seat position.
4. **Decoupled Dynamic State:** Seat availability and pricing are never baked into the 3D asset or the room registry. They are joined dynamically at runtime using the `areacode` mapping.
5. **Graceful 2D Fallback:** Any room lacking a published, validated 3D model automatically falls back to the dynamic 2D SVG grid implemented in Sprint 1A.7.

---

## 3. Revised Domain Model & Relational Constraints

```mermaid
erDiagram
    CINEMA_ROOMS ||--o{ ROOM_MODELS : "has logical"
    CINEMA_ROOMS ||--o{ ROOM_MODEL_VERSIONS : "owns versions via room_id"
    ROOM_MODELS ||--o{ ROOM_MODEL_VERSIONS : "versions"
    ROOM_MODEL_VERSIONS ||--o{ ROOM_SEAT_ANCHORS : "defines anchors"
    ROOM_MODEL_VERSIONS ||--o{ ROOM_SEAT_MAPPINGS : "binds mappings"
    ROOM_SEAT_ANCHORS ||--o| ROOM_SEAT_MAPPINGS : "mapped via composite (anchor_id, model_version_id)"
    CINEMA_ROOMS ||--o{ ROOM_MODEL_PUBLICATIONS : "publishes for room_id"
    ROOM_MODEL_VERSIONS ||--o{ ROOM_MODEL_PUBLICATIONS : "published via composite (model_version_id, room_id)"
    CGV_SOURCE_SNAPSHOTS ||--o| SNAPSHOT_ROOM_CONTEXTS : "persisted context via source_snapshot_id"
    CINEMA_ROOMS ||--o{ SNAPSHOT_ROOM_CONTEXTS : "resolved to"

    CINEMA_ROOMS {
        uuid id PK
        string cinema_id "CGV cinema ID (e.g. 014)"
        string room_code "Stable slug (e.g. cinema-1)"
        string display_name "Human label (e.g. Cinema 1)"
        string cgv_room_label "Normalized CGV session.room label"
        string screen_type "STANDARD, IMAX, 4DX"
        int total_physical_seats "Capacity hint"
        boolean is_active "Operational status"
        timestamp created_at
        timestamp updated_at
    }

    ROOM_MODELS {
        uuid id PK
        uuid room_id FK "1:1 with cinema_rooms, UNIQUE(id, room_id)"
        string name "Digital twin name"
        text description
        timestamp created_at
        timestamp updated_at
    }

    ROOM_MODEL_VERSIONS {
        uuid id PK
        uuid room_model_id FK
        uuid room_id FK "Composite FK (room_model_id, room_id), UNIQUE(id, room_id)"
        int version_number "Sequential >= 1"
        string status "DRAFT, VALIDATED, REJECTED, DEPRECATED"
        string asset_uri "URI to GLB asset (NOT NULL)"
        string asset_format "GLB only"
        bigint asset_file_size_bytes "NOT NULL > 0"
        string asset_sha256 "SHA-256 hash (NOT NULL)"
        jsonb coordinate_system "Axes, unit, origin, camera"
        jsonb geometry_metadata "Poly count, bounds, LOD"
        timestamp created_at
        timestamp validated_at "NULL for DRAFT/REJECTED, NOT NULL for VALIDATED/DEPRECATED"
    }

    ROOM_SEAT_ANCHORS {
        uuid id PK
        uuid model_version_id FK "UNIQUE(id, model_version_id)"
        string anchor_key "Stable key (e.g. A-01, SW-01L)"
        string row_label "Row label (e.g. A, B)"
        string seat_label "Seat label (e.g. 1, 2)"
        float position_x "Meters lateral"
        float position_y "Meters elevation"
        float position_z "Meters depth"
        float rotation_quaternion_x
        float rotation_quaternion_y
        float rotation_quaternion_z
        float rotation_quaternion_w
        string seat_type_hint "STANDARD, VIP, SWEET_BOX"
        boolean is_active
        jsonb metadata_json "Eye height, view angles"
        timestamp created_at
    }

    ROOM_SEAT_MAPPINGS {
        uuid id PK
        uuid model_version_id FK
        uuid anchor_id FK "Composite FK (anchor_id, model_version_id)"
        string cgv_areacode "CGV persistent seat ID"
        string cgv_row_label "Expected CGV row label"
        string cgv_seat_number "Expected CGV seat number"
        string couple_code "Optional Sweet Box pairing"
        string mapping_confidence "VERIFIED, MANUAL, CANDIDATE"
        timestamp created_at
    }

    ROOM_MODEL_PUBLICATIONS {
        uuid id PK
        uuid room_id FK
        uuid model_version_id FK "Composite FK (model_version_id, room_id)"
        boolean is_current "Partial unique: at most 1 active per room"
        string published_by "Operator or migration ID"
        string publication_reason "Initial publish, geometry update"
        jsonb validation_summary_json "Checksum, anchor count"
        timestamp effective_from
        timestamp effective_to "NULL if is_current=TRUE, NOT NULL if FALSE"
        timestamp created_at
    }

    SNAPSHOT_ROOM_CONTEXTS {
        uuid id PK
        uuid source_snapshot_id FK "1:1 with cgv_source_snapshots.id"
        string cinema_id "CGV cinema ID"
        string session_id "CGV session ID"
        string show_date "YYYY-MM-DD"
        string cgv_room_label "Raw room string from showtime"
        uuid resolved_room_id FK "Nullable FK to cinema_rooms.id"
        string resolution_status "RESOLVED, UNRESOLVED, AMBIGUOUS, UNREGISTERED"
        timestamp created_at
    }
```

---

## 4. Revised Table Definitions, Keys, and Constraints

### 4.1 Table: `cinema_rooms`

Represents one physical screening auditorium within a cinema complex.

```sql
CREATE TABLE cinema_rooms (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    cinema_id VARCHAR(64) NOT NULL,
    room_code VARCHAR(64) NOT NULL,
    display_name VARCHAR(128) NOT NULL,
    cgv_room_label VARCHAR(128) NOT NULL,
    screen_type VARCHAR(32) NOT NULL DEFAULT 'STANDARD',
    total_physical_seats INTEGER NULL,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    metadata_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT now(),
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT now(),
    CONSTRAINT uq_cinema_rooms_cinema_room_code UNIQUE (cinema_id, room_code),
    CONSTRAINT uq_cinema_rooms_cinema_cgv_label UNIQUE (cinema_id, cgv_room_label),
    CONSTRAINT ck_cinema_rooms_total_seats_positive CHECK (total_physical_seats IS NULL OR total_physical_seats > 0),
    CONSTRAINT ck_cinema_rooms_screen_type CHECK (screen_type IN ('STANDARD', 'IMAX', '4DX', 'GOLD_CLASS', 'STARIUM', 'LAMOUR', 'PREMIUM'))
);
```

### 4.2 Table: `room_models`

Represents the logical digital twin container for a physical screening room.

```sql
CREATE TABLE room_models (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    room_id UUID NOT NULL REFERENCES cinema_rooms(id) ON DELETE RESTRICT,
    name VARCHAR(128) NOT NULL,
    description TEXT NULL,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT now(),
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT now(),
    CONSTRAINT uq_room_models_room_id UNIQUE (room_id),
    CONSTRAINT uq_room_models_id_room UNIQUE (id, room_id)
);
```

### 4.3 Table: `room_model_versions`

Represents an immutable version of the room's geometry asset and spatial parameters.

```sql
CREATE TABLE room_model_versions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    room_model_id UUID NOT NULL,
    room_id UUID NOT NULL,
    version_number INTEGER NOT NULL,
    status VARCHAR(32) NOT NULL DEFAULT 'DRAFT',
    asset_uri VARCHAR(512) NOT NULL,
    asset_format VARCHAR(16) NOT NULL DEFAULT 'GLB',
    asset_file_size_bytes BIGINT NOT NULL,
    asset_sha256 VARCHAR(64) NOT NULL,
    coordinate_system JSONB NOT NULL,
    geometry_metadata_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT now(),
    validated_at TIMESTAMP WITH TIME ZONE NULL,
    CONSTRAINT fk_room_model_versions_model_room
        FOREIGN KEY (room_model_id, room_id)
        REFERENCES room_models(id, room_id)
        ON DELETE RESTRICT,
    CONSTRAINT uq_room_model_versions_model_version UNIQUE (room_model_id, version_number),
    CONSTRAINT uq_room_model_versions_id_room UNIQUE (id, room_id),
    CONSTRAINT ck_room_model_versions_version_positive CHECK (version_number >= 1),
    CONSTRAINT ck_room_model_versions_file_size_positive CHECK (asset_file_size_bytes > 0),
    CONSTRAINT ck_room_model_versions_format CHECK (asset_format = 'GLB'),
    CONSTRAINT ck_room_model_versions_status CHECK (status IN ('DRAFT', 'VALIDATED', 'REJECTED', 'DEPRECATED')),
    CONSTRAINT ck_room_model_versions_validated_timestamp CHECK (
        (status IN ('VALIDATED', 'DEPRECATED') AND validated_at IS NOT NULL) OR
        (status IN ('DRAFT', 'REJECTED') AND validated_at IS NULL)
    )
);
```

### 4.4 Table: `room_seat_anchors`

Represents the physical 3D spatial transformation of an individual seat in a specific model version.

```sql
CREATE TABLE room_seat_anchors (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    model_version_id UUID NOT NULL REFERENCES room_model_versions(id) ON DELETE RESTRICT,
    anchor_key VARCHAR(64) NOT NULL,
    row_label VARCHAR(16) NOT NULL,
    seat_label VARCHAR(16) NOT NULL,
    position_x DOUBLE PRECISION NOT NULL,
    position_y DOUBLE PRECISION NOT NULL,
    position_z DOUBLE PRECISION NOT NULL,
    rotation_quaternion_x DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    rotation_quaternion_y DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    rotation_quaternion_z DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    rotation_quaternion_w DOUBLE PRECISION NOT NULL DEFAULT 1.0,
    seat_type_hint VARCHAR(32) NOT NULL DEFAULT 'STANDARD',
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    metadata_json JSONB NULL,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT now(),
    CONSTRAINT uq_room_seat_anchors_id_version UNIQUE (id, model_version_id),
    CONSTRAINT uq_room_seat_anchors_version_key UNIQUE (model_version_id, anchor_key),
    CONSTRAINT uq_room_seat_anchors_version_row_seat UNIQUE (model_version_id, row_label, seat_label),
    CONSTRAINT ck_room_seat_anchors_seat_type_hint CHECK (seat_type_hint IN ('STANDARD', 'VIP', 'SWEET_BOX', 'UNKNOWN')),
    CONSTRAINT ck_room_seat_anchors_quaternion_normalized CHECK (
        (rotation_quaternion_x^2 + rotation_quaternion_y^2 + rotation_quaternion_z^2 + rotation_quaternion_w^2) BETWEEN 0.98 AND 1.02
    )
);
```

### 4.5 Table: `room_seat_mappings`

Binds a specific CGV seat identity (`areacode`) to a 3D anchor in a given model version.

```sql
CREATE TABLE room_seat_mappings (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    model_version_id UUID NOT NULL,
    anchor_id UUID NOT NULL,
    cgv_areacode VARCHAR(64) NOT NULL,
    cgv_row_label VARCHAR(16) NOT NULL,
    cgv_seat_number VARCHAR(16) NOT NULL,
    couple_code VARCHAR(32) NULL,
    mapping_confidence VARCHAR(32) NOT NULL DEFAULT 'VERIFIED',
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT now(),
    CONSTRAINT fk_room_seat_mappings_anchor_version
        FOREIGN KEY (anchor_id, model_version_id)
        REFERENCES room_seat_anchors(id, model_version_id)
        ON DELETE RESTRICT,
    CONSTRAINT uq_room_seat_mappings_version_anchor UNIQUE (model_version_id, anchor_id),
    CONSTRAINT uq_room_seat_mappings_version_areacode UNIQUE (model_version_id, cgv_areacode),
    CONSTRAINT ck_room_seat_mappings_confidence CHECK (mapping_confidence IN ('VERIFIED', 'MANUAL', 'CANDIDATE'))
);
```

### 4.6 Table: `room_model_publications`

Dedicated audit and publication state table governing the currently active published model version for each physical room.

```sql
CREATE TABLE room_model_publications (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    room_id UUID NOT NULL REFERENCES cinema_rooms(id) ON DELETE RESTRICT,
    model_version_id UUID NOT NULL,
    is_current BOOLEAN NOT NULL DEFAULT TRUE,
    published_by VARCHAR(128) NOT NULL,
    publication_reason VARCHAR(256) NOT NULL,
    validation_summary_json JSONB NOT NULL,
    effective_from TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT now(),
    effective_to TIMESTAMP WITH TIME ZONE NULL,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT now(),
    CONSTRAINT fk_room_model_publications_version_room
        FOREIGN KEY (model_version_id, room_id)
        REFERENCES room_model_versions(id, room_id)
        ON DELETE RESTRICT,
    CONSTRAINT ck_room_model_publications_current_status CHECK (
        (is_current = TRUE AND effective_to IS NULL) OR
        (is_current = FALSE AND effective_to IS NOT NULL)
    ),
    CONSTRAINT ck_room_model_publications_effective_dates CHECK (
        effective_to IS NULL OR effective_to >= effective_from
    )
);

CREATE UNIQUE INDEX ix_room_model_publications_single_current
    ON room_model_publications (room_id)
    WHERE is_current = TRUE;
```

### 4.7 Table: `snapshot_room_contexts` (Preserves Sprint 1A GET Snapshot Invariant)

Maintains the persistent showtime-to-room resolution linkage for persisted snapshots, enabling pure database-only resolution during GET calls without contacting CGV.

```sql
CREATE TABLE snapshot_room_contexts (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    source_snapshot_id UUID NOT NULL REFERENCES cgv_source_snapshots(id) ON DELETE RESTRICT,
    cinema_id VARCHAR(64) NOT NULL,
    session_id VARCHAR(64) NOT NULL,
    show_date VARCHAR(32) NOT NULL,
    cgv_room_label VARCHAR(128) NULL,
    resolved_room_id UUID NULL REFERENCES cinema_rooms(id) ON DELETE SET NULL,
    resolution_status VARCHAR(32) NOT NULL DEFAULT 'UNRESOLVED',
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT now(),
    CONSTRAINT uq_snapshot_room_contexts_snapshot_id UNIQUE (source_snapshot_id),
    CONSTRAINT ck_snapshot_room_contexts_status CHECK (
        resolution_status IN ('RESOLVED', 'UNRESOLVED', 'AMBIGUOUS', 'UNREGISTERED')
    ),
    CONSTRAINT ck_snapshot_room_contexts_resolution_consistency CHECK (
        (resolution_status = 'RESOLVED' AND resolved_room_id IS NOT NULL AND cgv_room_label IS NOT NULL) OR
        (resolution_status != 'RESOLVED' AND resolved_room_id IS NULL)
    )
);

CREATE INDEX ix_snapshot_room_contexts_showtime
    ON snapshot_room_contexts (cinema_id, session_id, show_date);
CREATE INDEX ix_snapshot_room_contexts_resolved_room
    ON snapshot_room_contexts (resolved_room_id)
    WHERE resolved_room_id IS NOT NULL;
```

---

## 5. Indexing Strategy

1. **`cinema_rooms`:**
   - Unique B-Tree on `(cinema_id, room_code)`.
   - Unique B-Tree on `(cinema_id, cgv_room_label)`.
   - Filtered index on `is_active`.
2. **`room_models`:**
   - Unique B-Tree on `(room_id)`.
   - Unique B-Tree on `(id, room_id)`.
3. **`room_model_versions`:**
   - Unique B-Tree on `(room_model_id, version_number)`.
   - Unique B-Tree on `(id, room_id)`.
   - Index on `(status)`.
4. **`room_seat_anchors`:**
   - Unique B-Tree on `(id, model_version_id)`.
   - Unique B-Tree on `(model_version_id, anchor_key)`.
   - Unique B-Tree on `(model_version_id, row_label, seat_label)`.
   - Composite B-Tree on `(model_version_id, is_active)`.
5. **`room_seat_mappings`:**
   - Unique B-Tree on `(model_version_id, anchor_id)`.
   - Unique B-Tree on `(model_version_id, cgv_areacode)`.
   - Lookup index on `(cgv_areacode)`.
   - Partial index on `(model_version_id, couple_code) WHERE couple_code IS NOT NULL`.
6. **`room_model_publications`:**
   - **Partial Unique Index:** `(room_id) WHERE is_current = TRUE` (enforces *at most one* active publication per room).
   - Composite index on `(model_version_id, room_id)`.
   - Index on `(room_id, effective_from)`.
7. **`snapshot_room_contexts`:**
   - Unique B-Tree on `(source_snapshot_id)`.
   - Composite B-Tree on `(cinema_id, session_id, show_date)`.
   - Filtered B-Tree on `(resolved_room_id) WHERE resolved_room_id IS NOT NULL`.

---

## 6. Version Immutability, Lifecycle States & Publication Workflow

### 6.1 State Machine & Definitions

```mermaid
stateDiagram-v2
    [*] --> DRAFT : Valid GLB Uploaded & Checksummed
    DRAFT --> VALIDATED : Automated Verification Passed (Geometry Frozen)
    DRAFT --> REJECTED : Ingestion / Topology Check Failed
    VALIDATED --> DEPRECATED : Flawed / Renovated Geometry Retired
    REJECTED --> [*]

    state "Publication Layer (room_model_publications)" as PubLayer {
        state "Active Publication (is_current=TRUE, effective_to=NULL)" as ActivePub
        state "Retired Publication (is_current=FALSE, effective_to=now())" as RetiredPub
        ActivePub --> RetiredPub : Superseded by New Version or Demoted
    }
```

- **`DRAFT`:** Version row created after asset upload with non-null `asset_uri`, `asset_file_size_bytes`, and `asset_sha256`. Anchors and mappings are attached. `validated_at IS NULL`.
- **`VALIDATED`:** Verification engine has validated asset integrity, anchor counts, non-zero transforms, and 100% seat mappings. `validated_at` is stamped. **The version and its geometry, anchors, and mappings become completely frozen.** Only `VALIDATED` versions are eligible for publication.
- **`REJECTED`:** Terminal failure state during preparation (e.g. corrupted GLB, missing seats, invalid normals). It was never valid (`validated_at IS NULL`) and can never be published.
- **`DEPRECATED`:** Administrative retirement of a previously validated version (e.g. auditorium renovated, acoustic baffles altered). `validated_at IS NOT NULL`. It cannot be published again.

### 6.2 Immutability Enforcement Strategy: Option B (Application-Enforced for MVP)

For the MVP, immutability is enforced via **Option B: Application-enforced immutability through `RoomService` and `RoomRepository`**:
1. All mutation methods (`add_anchor`, `update_mapping`, `update_draft_metadata`) execute within an atomic transaction.
2. The repository acquires a pessimistic lock on the parent version:
   ```sql
   SELECT status FROM room_model_versions WHERE id = :version_id FOR UPDATE;
   ```
3. If `status != 'DRAFT'`, the service immediately raises `VersionImmutableError` and aborts the transaction.
4. Direct database writes (e.g. manual psql queries by DBAs) bypass application validation and are explicitly outside the supported application contract.
5. Automated test suite in `tests/test_room_registry.py` explicitly tests and asserts that mutating `VALIDATED` or `DEPRECATED` versions raises `VersionImmutableError`.

*(Note: Option A with PostgreSQL `BEFORE UPDATE OR DELETE` triggers remains documented as a candidate infrastructure hardening task for Sprint 2).*

### 6.3 Permitted Column Modifications by Lifecycle Transition

| Table | Entity Transition | Permitted Column Updates | Prohibited Column Updates |
|:---|:---|:---|:---|
| `room_model_versions` | `DRAFT` $\to$ `VALIDATED` | `status = 'VALIDATED'`, `validated_at = now()` | `asset_uri`, `asset_sha256`, `asset_file_size_bytes`, `coordinate_system`, `version_number` |
| `room_model_versions` | `DRAFT` $\to$ `REJECTED` | `status = 'REJECTED'` | All geometry and asset columns |
| `room_model_versions` | `VALIDATED` $\to$ `DEPRECATED` | `status = 'DEPRECATED'` | All geometry, asset, coordinate, and anchor data |
| `room_seat_anchors` | Parent is `VALIDATED` | **NONE (Frozen)** | All columns immutable once parent version is `VALIDATED` |
| `room_seat_mappings`| Parent is `VALIDATED` | **NONE (Frozen)** | All columns immutable once parent version is `VALIDATED` |
| `room_model_publications` | Active $\to$ Retired | `is_current = false`, `effective_to = now()` | `room_id`, `model_version_id`, `effective_from`, `published_by` |

### 6.4 Publication Integrity & Concurrency Control

- The partial unique index `(room_id) WHERE is_current = TRUE` guarantees that **at most one** publication is active per room.
- **Zero current publications is a valid and standard state**, signifying that the physical room exists in the registry but runs in 2D fallback mode.
- **Publication Concurrency & Race Prevention:**
  `RoomService.publish_version` coordinates replacement atomically inside a single transaction using pessimistic row locking on `cinema_rooms`:
  ```sql
  -- 1. Lock physical room row to prevent concurrent publication races
  SELECT id FROM cinema_rooms WHERE id = :room_id FOR UPDATE;

  -- 2. Verify target model version eligibility (must be VALIDATED)
  SELECT status, room_id FROM room_model_versions WHERE id = :model_version_id;
  -- If status != 'VALIDATED' or room_id != :room_id: RAISE VersionIneligibleError

  -- 3. Retire existing active publication (if any)
  UPDATE room_model_publications
  SET is_current = FALSE, effective_to = now()
  WHERE room_id = :room_id AND is_current = TRUE;

  -- 4. Insert new current publication record
  INSERT INTO room_model_publications (room_id, model_version_id, is_current, published_by, publication_reason, validation_summary_json, effective_from, effective_to)
  VALUES (:room_id, :model_version_id, TRUE, :operator_id, :reason, :summary_json, now(), NULL);
  ```

---

## 7. Deterministic Room Label Normalization

Upstream CGV showtime sessions emit raw strings in `session.room` (e.g. `"Cinema 1"`, `"Cinema  1"`, `"CINEMA 1"`, `"Rạp 1"`, `"Gold Class"`).

Before matching against `cinema_rooms.cgv_room_label`, the system applies the following deterministic algorithm:

1. **Whitespace Trimming:** Strip all leading and trailing whitespace (`.strip()`).
2. **Whitespace Collapsing:** Replace any internal sequence of consecutive whitespace characters (including tabs, newlines, and non-breaking spaces `\u00a0`) with a single standard ASCII space (`" "`).
3. **Unicode Case-Folding:** Apply Unicode case-folding (`.casefold()`) to eliminate case discrepancies.
4. **Matching Rules:**
   - **Exactly 1 Match:** Status is `RESOLVED`. Binds `resolved_room_id`.
   - **0 Matches:** Status is `UNRESOLVED` (or `UNREGISTERED`). Sets `resolved_room_id = NULL`. Routes to 2D fallback. Never synthesizes phantom rooms.
   - **$>1$ Matches:** Status is `AMBIGUOUS`. Sets `resolved_room_id = NULL`. Logs an administrative warning and routes cleanly to 2D fallback. **Never silently selects an ambiguous room.**

---

## 8. 3D Coordinate System Specification & Blender Conversion

### 8.1 Coordinate System Standards

The coordinate system is a strict project convention based on **glTF 2.0 (ISO/IEC 12113:2022)** and **Right-Handed Cartesian** WebGL standards:

| Parameter | Standard Definition | Notes |
|:---|:---|:---|
| **Handedness** | Right-Handed ($+X$ Right, $+Y$ Up, $+Z$ Depth) | Native to glTF, WebGL, Three.js, React Three Fiber |
| **Unit of Distance** | Meters ($1.0 = 1\text{ meter}$) | Real-world physical scale |
| **Origin $(0, 0, 0)$** | Projection Screen Center-Bottom at Floor Level | Screen lies in the plane $Z = 0$, centered at $X = 0$. Floor level is $Y = 0$. |
| **$+X$ Axis (Lateral)** | Extends to the Right (from viewer perspective looking at the screen) | Negative $X$ is auditorium left; Positive $X$ is auditorium right. |
| **$+Y$ Axis (Elevation)** | Extends Upwards toward ceiling | Represents stadium seating step elevation ($+0.3\text{m}$ to $+0.45\text{m}$ per tier). |
| **$+Z$ Axis (Depth)** | Extends backwards into auditorium away from screen | Front row (Row A) has smallest positive $Z$ (e.g. $+5.0\text{m}$); back row has largest $Z$. |
| **Rotation** | Unit Quaternion $(Q_x, Q_y, Q_z, Q_w)$ | $Q_w = 1.0, Q_x = Q_y = Q_z = 0.0$ corresponds to looking directly forward towards the screen (along $-Z$). |

### 8.2 Blender-to-Runtime Conversion & Automated Validation

1. **Blender Coordinate Convention:** Blender uses $+Z$ Up and $+Y$ Forward natively.
2. **glTF Exporter Behavior:** The standard Blender glTF 2.0 exporter converts axes to $+Y$ Up, $+Z$ Backward (matching OpenGL/WebGL camera forward along $-Z$).
3. **Ingestion Verification Rules:**
   - Ingestion tooling inspects root transforms to ensure no negative scale factors exist.
   - Checks that all seat anchor positions have $Y \ge 0.0$ (seats cannot be below floor level).
   - Checks that front-row seats have $Z > 0.0$ (seats must be in front of the screen plane).
   - Checks that quaternion rotations satisfy $\left|Q_x^2 + Q_y^2 + Q_z^2 + Q_w^2 - 1.0\right| \le 0.02$.

### 8.3 MVP 3D Asset Format: GLB Only

- **Decision:** The MVP supports **GLB only** (`asset_format = 'GLB'`).
- **Justification:** Multi-file GLTF (`.gltf` JSON + `.bin` geometry + loose `.png`/`.jpg` textures) introduces external asset dependency tracking, broken relative texture paths on CDNs, and multi-file synchronization hazards. A `.glb` file is an atomic, self-contained binary container ensuring deterministic checksums and single-request client downloads. Multi-file GLTF is explicitly deferred.

---

## 9. Seat Identity, Normalization & Sweet Box Pricing Alignment

### 9.1 Physical Seat Identity: Authoritative Key

Sprint 1A investigation of raw CGV seatmap payloads confirmed:
1. `Seat.id` (e.g. "1", "2") is non-unique and repeats across every row.
2. `Seat.col` and `Seat.row` can be empty strings `""` for spatial walkaways/voids.
3. JSON array indices shift dynamically when layouts are adjusted.
4. **`areacode`** (e.g. `"00200501"`) is the immutable physical hardware identifier utilized by CGV's central ticketing engine to lock seat inventory.

`room_seat_mappings` uses `cgv_areacode` as the primary binding key, with `(cgv_row_label, cgv_seat_number)` retained for human verification.

### 9.2 Sweet Box Terminology Alignment with Sprint 1A.5

In accordance with Sprint 1A.5 and Sprint 1A.6 pricing semantics:

| Term | Domain Meaning | CGV Source Field | Selling Price Derivation |
|:---|:---|:---|:---|
| **Pair Price** | Upstream ticket price for the two-seat Sweet Box unit | `Seat.price` (e.g. 302,000 VND) | `selling_pair_price = original_pair_price + pair_delta` |
| **Per-Seat Upstream Value** | Upstream value attributed to one seat in the pair | `Seat.real_price` (e.g. 151,000 VND) | `real_price` preserved for audit; never substituted if missing |
| **Original Price** | Effective per-seat base price resolved during normalization | `Seat.real_price` or fallback `Seat.price // 2` (when `combo == 2`, price is even integer $\ge 0$) | $\text{selling\_price} = \text{original\_price} + \text{delta}$ |
| **Sweet Box Anchor Pair** | Discrete physical 3D transforms for left and right seats | Mapped via distinct `areacode`s sharing `couple_code` | Two anchors (`SW-01L`, `SW-01R`) enable individual POV camera placement while enforcing atomic selection. |

---

## 10. Integration with Sprint 1A Infrastructure & Snapshot Service

### 10.1 Preserving the Sprint 1A GET Snapshot Invariant

In Sprint 1A.7, the architecture established that **GET snapshot endpoints must NEVER call upstream CGV**.

To honor this contract without modifying existing `cgv_source_snapshots` or `pricing_snapshots` tables, the system introduces the `snapshot_room_contexts` table:

```
[Snapshot Creation Flow: POST /api/v1/seatmap-snapshots]
1. Outside DB tx: Fetch seat map via CGVSessionManager. In parallel, fetch showtime from CGV or local schedule cache to extract session.room.
2. Inside DB tx:
   - Insert CGVSourceSnapshotRecord & PricingSnapshotRecord.
   - Run RoomResolutionService.normalize(session.room) and query cinema_rooms.
   - Insert SnapshotRoomContextRecord (source_snapshot_id, cinema_id, session_id, show_date, cgv_room_label, resolved_room_id, resolution_status).
3. If resolved and published: Return 3D enriched response.
   Otherwise: Return valid 2D fallback.

[Snapshot Retrieval Flow: GET /api/v1/seatmap-snapshots/{id} & /latest]
1. ZERO CGV NETWORK CALLS.
2. Query CGVSourceSnapshotRecord & PricingSnapshotRecord from PostgreSQL.
3. Query SnapshotRoomContextRecord by source_snapshot_id.
4. If resolved_room_id IS NOT NULL:
   - Query active publication in room_model_publications for resolved_room_id.
   - If active publication exists: enrich SeatPositionSchema with 3D anchors from PostgreSQL.
   - If no active publication exists: return valid 2D fallback (has_3d_model = false).
5. If resolved_room_id IS NULL or snapshot_room_contexts is missing:
   - Return valid 2D fallback (has_3d_model = false).
```

### 10.2 Decoupled Responsibilities

```mermaid
flowchart TD
    subgraph "Snapshot Creation Flow (POST)"
        A["POST /seatmap-snapshots (cinema_id, session_id, show_date)"] --> B["Fetch CGV Seatmap (Outside DB Tx)"]
        A --> C["Fetch CGV Showtime / Read Cache (Outside DB Tx)"]
        B & C --> D["Begin DB Transaction"]
        D --> E["Insert cgv_source_snapshots & pricing_snapshots"]
        D --> F["Match cinema_rooms by normalized(cgv_room_label)"]
        F --> G["Insert snapshot_room_contexts"]
        G --> H["Commit DB Transaction"]
        H --> I{"Resolved & Published?"}
        I -- "Yes" --> J["Return 3D Enriched Snapshot Response"]
        I -- "No" --> K["Return Standard 2D Fallback Response"]
    end

    subgraph "Snapshot Retrieval Flow (GET - Zero CGV Calls)"
        L["GET /seatmap-snapshots/{id} or /latest"] --> M["Read cgv_source_snapshots & pricing_snapshots from DB"]
        M --> N["Read snapshot_room_contexts by source_snapshot_id"]
        N --> O{"resolved_room_id present?"}
        O -- "No / Missing" --> P["Return Standard 2D Fallback Response"]
        O -- "Yes" --> Q{"Active publication in room_model_publications?"}
        Q -- "Yes" --> R["Load 3D Anchors from DB & Enrich Response"]
        Q -- "No" --> P
    end
```

---

## 11. Database Migration Strategy (Alembic)

The schema will be introduced in revision `0003_create_room_registry_tables.py`, building cleanly upon `0002_create_snapshot_tables`:

```
0001_create_pricing_configs
            │
            ▼
0002_create_snapshot_tables
            │
            ▼
0003_create_room_registry_tables (Sprint 1B.1.2)
```

### 11.1 Reversibility and Dependency Order

```python
def upgrade() -> None:
    # 1. cinema_rooms
    # 2. room_models
    # 3. room_model_versions (composite FK to room_models)
    # 4. room_seat_anchors (composite unique (id, model_version_id))
    # 5. room_seat_mappings (composite FK to room_seat_anchors)
    # 6. room_model_publications (composite FK to room_model_versions + partial unique index)
    # 7. snapshot_room_contexts (FK to cgv_source_snapshots.id + FK to cinema_rooms.id)
    pass

def downgrade() -> None:
    # Drop in strict reverse dependency order:
    # 1. snapshot_room_contexts
    # 2. room_model_publications
    # 3. room_seat_mappings
    # 4. room_seat_anchors
    # 5. room_model_versions
    # 6. room_models
    # 7. cinema_rooms
    pass
```

All foreign keys use `ON DELETE RESTRICT` (with `ON DELETE SET NULL` on `snapshot_room_contexts.resolved_room_id`) to ensure zero accidental cascading deletions.

---

## 12. Proposed Files for Sprint 1B.1.2 Implementation

```
cgv-mcp/
├── alembic/versions/
│   └── 0003_create_room_registry_tables.py
├── src/app/db/models/
│   └── room.py                      # SQLAlchemy ORM models for all 7 room registry entities
├── src/app/schemas/
│   └── rooms.py                     # Pydantic v2 schemas for room, model, version, anchor, mapping
├── src/app/services/rooms/
│   ├── __init__.py
│   ├── models.py                    # Immutable domain models and coordinate specifications
│   ├── repository.py                # Async SQLAlchemy room repository with pessimistic locking
│   ├── service.py                   # RoomService publication and lifecycle business logic
│   ├── resolution.py                # RoomResolutionService showtime normalization & context lookup
│   └── exceptions.py                # RoomNotFoundError, VersionImmutableError, VersionIneligibleError
└── tests/
    └── test_room_registry.py        # Complete unit and PostgreSQL integration test suite
```

---

## 13. Architectural Invariants, Guarantees & Fallback Matrix

### 13.1 Database-Enforced Invariants
1. **Mapping Version Isolation:** Enforced via `FOREIGN KEY (anchor_id, model_version_id) REFERENCES room_seat_anchors(id, model_version_id)`. Anchors cannot cross versions.
2. **Publication Room Isolation:** Enforced via `FOREIGN KEY (model_version_id, room_id) REFERENCES room_model_versions(id, room_id)`. Publications cannot associate Room A with a model version of Room B.
3. **Single Active Publication:** Enforced via `CREATE UNIQUE INDEX ix_room_model_publications_single_current ON room_model_publications (room_id) WHERE is_current = TRUE`.
4. **Publication Consistency:** Enforced via `CHECK ((is_current = TRUE AND effective_to IS NULL) OR (is_current = FALSE AND effective_to IS NOT NULL))` and `CHECK (effective_to IS NULL OR effective_to >= effective_from)`.
5. **Lifecycle Timestamp Consistency:** Enforced via `CHECK ((status IN ('VALIDATED', 'DEPRECATED') AND validated_at IS NOT NULL) OR (status IN ('DRAFT', 'REJECTED') AND validated_at IS NULL))`.
6. **Non-Null Asset Invariant:** `asset_uri`, `asset_file_size_bytes`, `asset_sha256` are strictly `NOT NULL` with check `asset_file_size_bytes > 0`.
7. **Snapshot Room Context 1:1 Binding:** `UNIQUE(source_snapshot_id)` on `snapshot_room_contexts`.

### 13.2 Application-Enforced Invariants
1. **Validation Immutability (Option B):** Mutations on `room_model_versions`, `room_seat_anchors`, or `room_seat_mappings` verify `parent_version.status == 'DRAFT'` under pessimistic row lock (`FOR UPDATE`); otherwise, raise `VersionImmutableError`.
2. **Publication Eligibility:** `RoomService.publish_version` asserts `status == 'VALIDATED'`; `DRAFT`, `REJECTED`, or `DEPRECATED` versions raise `VersionIneligibleError`.
3. **Publication Replacement Concurrency:** `RoomService` locks the `cinema_rooms` row (`FOR UPDATE`) to serialize concurrent publication calls.
4. **Zero CGV Calls on GET:** Handled by `SnapshotService` and `RoomResolutionService` reading only `snapshot_room_contexts` and PostgreSQL tables.

### 13.3 Fallback Conditions Matrix (2D SVG Grid Served)

| Scenario | Room Context Status | Active Publication | Client Experience | Error Thrown? |
|:---|:---:|:---:|:---:|:---:|
| **Physical Room Unregistered** | `UNREGISTERED` | None | Clean 2D SVG Grid | No (HTTP 200/201) |
| **Room Label Ambiguous ($>1$ matches)** | `AMBIGUOUS` | None | Clean 2D SVG Grid + Warning logged | No (HTTP 200/201) |
| **Room Has No Published 3D Model** | `RESOLVED` | None (0 active) | Clean 2D SVG Grid | No (HTTP 200/201) |
| **Showtime Ingested without Room Label** | `UNRESOLVED` | None | Clean 2D SVG Grid | No (HTTP 200/201) |
| **Historical Snapshot Queried (No Context)**| Missing row | None | Clean 2D SVG Grid | No (HTTP 200) |
| **Room Registered with Active Publication** | `RESOLVED` | 1 active version | **Interactive 3D Auditorium** | No (HTTP 200/201) |

### 13.4 Remaining Limitations
1. **Dynamic Upstream Renovations:** If CGV introduces a new seat row or changes Sweet Box pairs in physical cinema without notifying the platform, the seatmap snapshot will report unmapped seats until an updated model version is authored.
2. **Blender Coordinate Drift:** Modelers who neglect the standard glTF export settings may export unnormalized scene hierarchies; automated ingestion checks catch this and transition the version to `REJECTED`.
