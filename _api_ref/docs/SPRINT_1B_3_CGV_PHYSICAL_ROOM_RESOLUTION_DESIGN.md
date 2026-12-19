# SPRINT 1B.3 — CGV PHYSICAL ROOM RESOLUTION & MAPPING ARCHITECTURE DESIGN

**Version:** 1.0  
**Status:** Architecture Review Candidate  
**Author:** Senior Backend Integration & 3D Systems Architect  
**Project:** CGV 3D Booking Assistance Platform  
**Target Subsystem:** Physical Room Resolution, Room Mapping Registry, and Historical Snapshot Binding  
**Current Alembic Head:** `0003_create_room_registry_tables`  

---

## 1. Executive Summary & Project Context

### 1.1 Context and Scope
The CGV 3D Booking Assistance Platform is an independent booking-assistance platform that enhances cinema seat selection by mapping upstream CGV showtime and seatmap data to spatial 3D digital twins. **This platform is NOT an official CGV website or official CGV booking platform.**

Upstream cinema chains periodically change auditorium room names, alter numbering schemes, append branding suffixes (e.g., "Cinema 1", "Phòng chiếu 01", "Screen 1 - Starium", "Gold Class"), or deliver incomplete metadata across different API endpoints. In previous sprints:
- **Sprint 1A:** Developed read-only CGV integrations (`CGVAdapter`, `CGVSessionManager`, `CGVNormalizer`), pricing engine (`PricingService`), and immutable snapshot storage (`SnapshotService`).
- **Sprint 1B.1:** Introduced the Room Registry relational schema (`cinema_rooms`, `room_models`, `room_model_versions`, `room_model_publications`, `snapshot_room_contexts`), repositories, and initial `RoomResolutionService`.
- **Sprint 1B.2:** Built the 3D asset storage subsystem (`AssetStorageProvider`), `GLBValidator`, `RoomAssetService`, and asset delivery endpoints with HMAC-SHA256 capability tokens.

### 1.2 The Core Problem
Empirical audit of the existing codebase reveals that seatmap snapshots created via `POST /api/v1/seatmap-snapshots` consistently persist with `resolution_status = 'UNRESOLVED'`. This occurs because:
1. The upstream CGV seatmap endpoint (`/api/ticket/seatmap`) returns **only** seat grid coordinates (`SeatRow`, `Seat`) and **zero** auditorium room identifiers.
2. The auditorium room name (`session.room`) is emitted **only** by the CGV schedule endpoints (`/cinemas/catalog_mobile/siteschedules/...` and `/cinemas/catalog_mobile/movieSchedules/...`).
3. The existing `CreateSeatMapSnapshotRequest` schema does not accept or automatically discover the room label from the schedule.
4. The existing `cinema_rooms` schema couples the room identity to a single string column `cgv_room_label` with a unique constraint `uq_cinema_rooms_cinema_cgv_label`, making it impossible to support alias labels, label changes, or manual verification provenance without corrupting historical references.

### 1.3 Sprint Objectives
This architecture specification defines the canonical contract and deterministic resolution pipeline to bridge CGV physical screening rooms and internal `cinema_rooms` records. It establishes:
1. Upstream field provenance and schedule-to-seatmap bridging.
2. Robust, Unicode-aware Vietnamese text normalization preserving original raw values.
3. A multi-tier deterministic resolution engine (`EXACT_MATCH`, `VERIFIED_MAPPING`, `AMBIGUOUS`, `UNRESOLVED`, `CONFLICT`).
4. Decoupling of physical room identity from upstream string volatility via an audited `cgv_room_mappings` schema extension.
5. Snapshot historical binding immutability guaranteeing zero historical rewrites.

---

## 2. Current-State Repository Findings & Diagnostic Analysis

### 2.1 Existing Room Registry Schema (Migration `0003_create_room_registry_tables`)
The physical room entity is defined in `src/app/db/models/room.py` via `CinemaRoomRecord`:
```python
class CinemaRoomRecord(Base):
    __tablename__ = "cinema_rooms"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    cinema_id: Mapped[str] = mapped_column(String(64), nullable=False)
    room_code: Mapped[str] = mapped_column(String(64), nullable=False)
    display_name: Mapped[str] = mapped_column(String(128), nullable=False)
    cgv_room_label: Mapped[str] = mapped_column(String(128), nullable=False)
    screen_type: Mapped[str] = mapped_column(String(32), nullable=False, default="STANDARD")
    total_physical_seats: Mapped[int | None] = mapped_column(Integer, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    __table_args__ = (
        UniqueConstraint("cinema_id", "room_code", name="uq_cinema_rooms_cinema_room_code"),
        UniqueConstraint("cinema_id", "cgv_room_label", name="uq_cinema_rooms_cinema_cgv_label"),
        CheckConstraint("screen_type IN ('STANDARD', 'IMAX', '4DX', 'GOLD_CLASS', 'STARIUM', 'LAMOUR', 'PREMIUM')"),
    )
```

### 2.2 Historical Snapshot Binding (`snapshot_room_contexts`)
Binding between source snapshots and 3D room models is tracked in `SnapshotRoomContextRecord`:
```python
class SnapshotRoomContextRecord(Base):
    __tablename__ = "snapshot_room_contexts"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    source_snapshot_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("cgv_source_snapshots.id", ondelete="CASCADE"), nullable=False
    )
    cinema_id: Mapped[str] = mapped_column(String(64), nullable=False)
    session_id: Mapped[str] = mapped_column(String(64), nullable=False)
    show_date: Mapped[str] = mapped_column(String(10), nullable=False)
    cgv_room_label: Mapped[str | None] = mapped_column(String(128), nullable=True)
    resolved_room_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("cinema_rooms.id", ondelete="SET NULL"), nullable=True
    )
    resolved_model_version_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("room_model_versions.id", ondelete="SET NULL"), nullable=True
    )
    publication_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("room_model_publications.id", ondelete="SET NULL"), nullable=True
    )
    resolution_status: Mapped[str] = mapped_column(String(32), nullable=False)
```

### 2.3 Diagnostic: Why API-Created Snapshots Are Currently `UNRESOLVED`
1. **API Schema Omission:** In `src/app/schemas/seatmap_snapshots.py`, `CreateSeatMapSnapshotRequest` defines only:
   ```python
   class CreateSeatMapSnapshotRequest(BaseModel):
       cinema_id: str
       session_id: str
       show_date: str
   ```
   Notice that `cgv_room_label` is **absent** from the request payload.
2. **Endpoint Delegation:** In `src/app/api/routes/seatmap_snapshots.py`:
   ```python
   bundle = await snapshot_service.fetch_and_create_snapshot(
       db,
       cinema_id=payload.cinema_id,
       session_id=payload.session_id,
       show_date=payload.show_date,
   )
   ```
   The endpoint does not pass `cgv_room_label`, so it defaults to `None`.
3. **SnapshotService Behavior:** In `src/app/services/snapshots/service.py`:
   `SnapshotService.fetch_and_create_snapshot()` invokes `RoomResolutionService.create_snapshot_room_context()` with `cgv_room_label=None`.
4. **Resolution Fallback:** In `src/app/services/room_resolution_service.py`:
   ```python
   normalized_target = normalize_room_label(room_label)
   if not normalized_target:
       return None, RoomResolutionStatus.UNRESOLVED
   ```
   When `room_label` is `None`, the resolution engine immediately aborts and returns `(None, RoomResolutionStatus.UNRESOLVED)`.

---

## 3. Actual CGV Upstream Data-Field Evidence (Empirical Verification)

To establish architectural ground truth, every relevant CGV upstream endpoint and its response structure was audited against the live adapter, models, and empirical sample payloads in the repository.

### 3.1 Upstream Endpoint Audit Matrix

| Operation | Upstream HTTP Endpoint | Transport / Source File | Room / Auditorium Data Present? | Fields Emitted |
| :--- | :--- | :--- | :--- | :--- |
| **Cinema Schedules** | `GET /cinemas/catalog_mobile/siteschedules/id/{cinema_id}/date/{date}` | `src/app/integrations/cgv/adapter.py`<br>`src/cgv_mcp/server.py` | **YES** | `session.id` (int)<br>`session.cinema_id` (str)<br>`session.room` (str)<br>`session.theater` (str)<br>`session.time` (str)<br>`session.cinox_endtime` (str) |
| **Movie Schedules** | `GET /cinemas/catalog_mobile/movieSchedules/sku/{sku}/date/{date}` | `src/app/integrations/cgv/adapter.py`<br>`src/cgv_mcp/server.py` | **YES** | `session.id` (int)<br>`session.cinema_id` (str)<br>`session.room` (str)<br>`session.theater` (str)<br>`session.time` (str) |
| **Seat Map** | `POST /api/ticket/seatmap`<br>*(Signed with HMAC-SHA256)* | `src/app/integrations/cgv/session.py`<br>`test_seatmap.py`<br>`seatmap_result.json` | **NO** | `data: List[SeatRow]`<br>Rows contain `label` (str), `seats: List[Seat]` (`id`, `col`, `row`, `seat_type_name`, `areacode`, `price`, `status`).<br>**Zero room metadata.** |
| **Cinema Catalog** | `GET /api/cinema/list` | `src/app/integrations/cgv/adapter.py`<br>`src/cgv_mcp/server.py` | **NO** | `city_group.cinemas`<br>(`id`, `code`, `name`, `address`, `latitude`, `longitude`, `specials`). |

### 3.2 Empirical Payload Evidence from Repository

#### A. Upstream Schedule Session Payload (`src/cgv_mcp/models.py`)
```json
{
  "id": 104523,
  "cinema_id": "006",
  "time": "14:30",
  "cinox_endtime": "16:45",
  "room": "Cinema 3",
  "theater": "CGV CT Plaza",
  "is_booking": true,
  "code": "2D",
  "remaining_seats": 142,
  "sub_type": "Digital",
  "showing_date_time": "2026-11-23 14:30:00",
  "showing_type": "Standard"
}
```
*Fact:* The room name string is stored exclusively in `session.room`. There is no dedicated integer `auditorium_id` or alphanumeric `screen_id`.

#### B. Upstream Seat Map Payload (`seatmap_result.json`)
```json
{
  "data": [
    {
      "label": "A",
      "seats": [
        { "col": "", "row": "" },
        {
          "id": "10",
          "seat_type_name": "Standard",
          "seat_type_color": "#ab9c90",
          "areacode": "00200501",
          "areanumber": "00200501",
          "areacat_code": "00200501",
          "status": "Empty",
          "price": 79000,
          "real_price": 79000
        }
      ]
    }
  ]
}
```
*Fact:* Root keys consist solely of `dict_keys(['data'])`. No header, footer, or metadata contains the room name, room code, or screen identifier.

### 3.3 Core Upstream Finding
> [!IMPORTANT]
> A seatmap snapshot request initiated solely with `(cinema_id, session_id, show_date)` cannot determine the physical room identity from the seatmap endpoint alone.
> The platform must either:
> 1. Accept `cgv_room_label` optionally from the client (which retrieved it from showtimes).
> 2. Or bridge the showtime schedule using `(cinema_id, session_id, show_date)` to automatically look up `session.room`.

---

## 4. Canonical Physical Room Identity Contract

To guarantee data integrity and prevent cross-cinema or cross-auditorium corruption, room identity must adhere to a strict canonical contract.

### 4.1 Identity Tuple Specification
A physical room entity possesses both an internal immutable platform identity and one or more external upstream mappings:

```
Canonical Room Identity = (cinema_id, internal_room_code)
```

1. **`cinema_id` (string, max 64 chars):** Upstream CGV cinema identifier (e.g., `"006"` for CT Plaza, `"018"` for Vincom Landmark 81). **Room identity is strictly cinema-scoped.** Under no circumstances may a room be resolved globally across cinemas.
2. **`internal_room_code` (string, max 64 chars):** Platform-controlled, human-readable, URL-safe slug that is permanent for the physical auditorium (e.g., `"cin-01"`, `"imax-laser"`, `"gold-class-1"`). Unique per cinema.
3. **`room_id` (UUIDv4):** Primary key in `cinema_rooms.id`. Immutable identifier referenced by 3D room models, versions, seat anchors, and snapshot contexts.
4. **`raw_cgv_room_label` (string, max 128 chars):** The exact verbatim string extracted from CGV's `session.room` (e.g., `"Cinema  01 "`, `"Phòng 3"`, `"Screen 1 (IMAX)"`).
5. **`normalized_cgv_room_label` (string, max 128 chars):** Deterministically sanitized, case-folded, prefix-normalized token used for index lookups.

### 4.2 Separation of Concerns: Entity vs. Volatile Label
In the existing database schema, `cinema_rooms.cgv_room_label` is coupled directly to the room record with a unique constraint. This creates three critical failure modes:
1. **Label Volatility:** If CGV updates a room from `"Cinema 1"` to `"Cinema 01"`, modifying `cinema_rooms.cgv_room_label` breaks historical lookups if snapshots rely on direct equality.
2. **Multi-Label Aliasing:** Upstream schedules may occasionally emit `"Cinema 1"` in one interface and `"Phòng 1"` in another. A 1:1 column cannot support aliases.
3. **Auditing & Provenance:** There is no field to record who verified the mapping, when it was verified, or what confidence level was assigned.

**Architectural Decision:** Decouple room definitions from room labels. The `cinema_rooms` table represents the **physical auditorium**. A new child mapping table (`cgv_room_mappings`) represents **upstream CGV label bindings** pointing to that auditorium.

---

## 5. Normalization Engine Specification

Vietnamese cinema chains exhibit diverse string formatting patterns across web, mobile apps, and ticketing kiosks. The normalization engine must be pure, deterministic, and idempotent.

### 5.1 Normalization Pipeline Stages

```mermaid
flowchart LR
    Raw["Raw CGV Label<br>(e.g. '  Phòng Chiếu  03 (2D) ')"] --> S1["1. Strip & Whitespace Collapse<br>'Phòng Chiếu 03 (2D)'"]
    S1 --> S2["2. Strip Ephemeral Suffixes<br>'Phòng Chiếu 03'"]
    S2 --> S3["3. Case-Folding & Diacritic Stripping<br>'phong chieu 03'"]
    S3 --> S4["4. Canonical Prefix Harmonization<br>'screen-3'"]
```

### 5.2 Step-by-Step Rules

1. **Whitespace Normalization:**
   - Strip leading and trailing whitespace.
   - Replace consecutive whitespace characters (including tabs `\t`, non-breaking spaces `\u00A0`, and zero-width spaces `\u200B`) with a single ASCII space `\u0020`.
2. **Format/Tech Suffix Removal:**
   - Remove parenthesized format/tech suffixes that represent projection format rather than the physical room identity, such as:
     `\s*\((2d|3d|digital|lồng tiếng|phụ đề|sub|dub|laser|atmos)\)` (case-insensitive).
3. **Unicode Normalization & Case-Folding:**
   - Apply Unicode NFKC normalization.
   - Apply full case-folding (`.casefold()`).
4. **Vietnamese Diacritic Stripping for Matching Key:**
   - Standardize Vietnamese characters: `phòng` -> `phong`, `chiếu` -> `chieu`, `rạp` -> `rap`.
5. **Prefix Harmonization & Number Canonicalization:**
   - Common prefixes indicating a screening room:
     - English: `cinema`, `screen`, `auditorium`, `hall`, `theater`, `room`.
     - Vietnamese: `phong`, `phong chieu`, `rap`.
   - Strip leading zeroes in auditorium numbers:
     - `"Cinema 01"` -> prefix `cinema`, number `1`.
     - `"Phòng 01"` -> prefix `phong`, number `1`.
     - `"Screen 1"` -> prefix `screen`, number `1`.
   - When the normalized text matches `<prefix>\s*(\d+)`, produce a canonical token:
     `room-num-{digits}` (e.g., `room-num-1`).
   - For special branded halls without numbers (e.g., `"Gold Class"`, `"IMAX"`, `"L'amour"`, `"Starium"`):
     Normalize by collapsing spaces and stripping punctuation (e.g., `"gold-class"`, `"imax"`, `"lamour"`).

### 5.3 Test Case Normalization Examples

| Raw CGV Upstream Label | Cleaned Display Label | Normalized Lookup Key | Notes |
| :--- | :--- | :--- | :--- |
| `"Cinema 01"` | `"Cinema 1"` | `room-num-1` | Leading zero stripped |
| `"Cinema 1"` | `"Cinema 1"` | `room-num-1` | Matches `"Cinema 01"` |
| `"Phòng 01"` | `"Phòng 1"` | `room-num-1` | Vietnamese prefix mapped |
| `"PHÒNG 1"` | `"Phòng 1"` | `room-num-1` | Case-folded |
| `"Screen 1 (2D)"` | `"Screen 1"` | `room-num-1` | Suffix stripped |
| `"Screen 01"` | `"Screen 1"` | `room-num-1` | Leading zero stripped |
| `"Cinema 12"` | `"Cinema 12"` | `room-num-12` | Multi-digit room |
| `"Gold Class 1"` | `"Gold Class 1"` | `gold-class-1` | Special branded room |
| `"GOLD CLASS"` | `"Gold Class"` | `gold-class` | Single branded hall |
| `"L'amour"` | `"L'amour"` | `lamour` | Punctuation stripped |
| `"IMAX Laser"` | `"IMAX Laser"` | `imax-laser` | Screen type included |

> [!WARNING]
> Normalization generates a **lookup key** for fast candidate search. The database must **always store the raw upstream label** in `cgv_room_mappings.raw_cgv_room_label` and `snapshot_room_contexts.cgv_room_label` to preserve full audit provenance.

---

## 6. Deterministic Resolution Pipeline & Outcome State Machine

The room resolution process is a deterministic state machine with strictly defined evidence criteria and zero guesswork.

```mermaid
flowchart TD
    Start["Input: cinema_id, session_id, show_date, raw_label?"] --> HasLabel{"Is raw_label provided?"}
    
    HasLabel -- "No" --> FetchSchedule["Query Schedule Cache / Schedule API<br>Match session_id to extract session.room"]
    HasLabel -- "Yes" --> Normalize["Normalize Label<br>Generate normalized_key"]
    
    FetchSchedule --> FoundRoom{"Found session.room?"}
    FoundRoom -- "No" --> Unresolved["UNRESOLVED<br>(Zero room identity available)"]
    FoundRoom -- "Yes" --> Normalize
    
    Normalize --> QueryMappings["Query active cgv_room_mappings<br>WHERE cinema_id = ? AND normalized_key = ?"]
    
    QueryMappings --> MappingCount{"Matches in cgv_room_mappings?"}
    
    MappingCount -- "1 Active Verified" --> CheckConflict{"Target room matches active cinema_room?"}
    MappingCount -- "> 1 Active" --> Ambiguous["AMBIGUOUS<br>(Multiple candidate rooms)"]
    MappingCount -- "0 Matches" --> QueryDirectRooms["Fallback: Query cinema_rooms.cgv_room_label<br>WHERE cinema_id = ?"]
    
    CheckConflict -- "Valid" --> CheckType{"mapping_type?"}
    CheckType -- "MANUAL_VERIFIED" --> Verified["VERIFIED_MAPPING"]
    CheckType -- "EXACT_AUTO" --> Exact["EXACT_MATCH"]
    CheckConflict -- "Mismatch / Inactive" --> Conflict["CONFLICT<br>(Mapping points to invalid room)"]
    
    QueryDirectRooms --> DirectCount{"Matches on cinema_rooms?"}
    DirectCount -- "1 Match" --> Exact
    DirectCount -- "> 1 Matches" --> Ambiguous
    DirectCount -- "0 Matches" --> Unresolved
```

### 6.1 State Definitions and Evidence Criteria

| Outcome Status | Relational Evidence Required | Resulting `resolved_room_id` | 3D Model Bound? | Operational Meaning |
| :--- | :--- | :--- | :--- | :--- |
| **`EXACT_MATCH`** | Exactly one active `cinema_room` in `cinema_id` has a normalized `cgv_room_label` (or an active `EXACT_AUTO` mapping) matching the input key. Zero conflicting mappings. | `cinema_room.id` (UUID) | **YES** (if current publication exists) | Room identity established automatically with 100% confidence. |
| **`VERIFIED_MAPPING`** | Exactly one active row in `cgv_room_mappings` with `mapping_type = 'MANUAL_VERIFIED'` and `status = 'ACTIVE'` matches `(cinema_id, normalized_key)`. | `cinema_room.id` (UUID) | **YES** (if current publication exists) | Human administrator explicitly verified this label mapping. Takes precedence over auto matching. |
| **`AMBIGUOUS`** | Query returns $> 1$ active rooms or conflicting mappings for `(cinema_id, normalized_key)`. | `None` | **NO** | Resolution halts safely. System refuses to guess between candidates. |
| **`UNRESOLVED`** | Label is missing, or query returns 0 matches in both `cgv_room_mappings` and `cinema_rooms` for `cinema_id`. | `None` | **NO** | Room is unmapped or unregistered. Snapshot proceeds with 2D pricing only. |
| **`CONFLICT`** | Label was previously mapped to Room A, but upstream metadata indicates Room B (e.g., screen type mismatch: `IMAX` mapped to `STANDARD`, or seat count mismatch $> 30\%$). | `None` | **NO** | Flagged for administrative investigation. Asset delivery blocked. |

### 6.2 Guardrails Against Misassignment
1. **Never Fall Back Globally:** If a room label `"Cinema 1"` exists at Cinema `"001"` but not Cinema `"006"`, it must evaluate to `UNRESOLVED` for Cinema `"006"`.
2. **Never Auto-Bind on Ambiguity:** If `"Cinema 1"` matches both Room `"cin-01"` and Room `"cin-01-vip"`, the result is `AMBIGUOUS`.
3. **Zero Guesswork:** If a room cannot be resolved, `snapshot_room_contexts.resolution_status` is marked `UNRESOLVED` or `AMBIGUOUS`. The 2D seatmap snapshot and pricing calculations complete normally; only 3D room binding is omitted.

---

## 7. SnapshotService Integration Contract & Historical Immutability

### 7.1 Where Does `cgv_room_label` Come From?

As proven in Section 3, CGV's `POST /api/ticket/seatmap` API never returns the room name. Therefore, `SnapshotService` must obtain `cgv_room_label` via a defined two-tier discovery process:

```mermaid
sequenceDiagram
    autonumber
    actor Client as API Client / Frontend
    participant API as FastAPI Route
    participant SnapSvc as SnapshotService
    participant SchedCache as Schedule Cache / Adapter
    participant CGV as CGV Mobile API
    participant ResSvc as RoomResolutionService
    participant DB as PostgreSQL DB

    Client->>API: POST /api/v1/seatmap-snapshots<br>{cinema_id, session_id, show_date, cgv_room_label?}
    API->>SnapSvc: fetch_and_create_snapshot(...)
    
    alt cgv_room_label provided by client
        Note over SnapSvc: Use provided cgv_room_label
    else cgv_room_label is None
        SnapSvc->>SchedCache: get_session_room(cinema_id, session_id, show_date)
        alt Cache Miss
            SchedCache->>CGV: GET /cinemas/catalog_mobile/siteschedules/id/{cinema_id}/date/{show_date}
            CGV-->>SchedCache: CinemaScheduleResponse
        end
        SchedCache-->>SnapSvc: Discovered session.room (e.g. "Cinema 3")
    end

    Note over SnapSvc: Fetch raw seatmap & calculate pricing (outside DB tx)
    SnapSvc->>CGV: POST /api/ticket/seatmap
    CGV-->>SnapSvc: Raw Seatmap

    Note over SnapSvc,DB: Begin Atomic Database Transaction
    SnapSvc->>DB: Persist CGVSourceSnapshot & PricingSnapshot
    SnapSvc->>ResSvc: create_snapshot_room_context(source_snapshot_id, cinema_id, session_id, show_date, cgv_room_label)
    ResSvc->>DB: Query Room & Active Publication (SELECT FOR SHARE)
    ResSvc->>DB: INSERT INTO snapshot_room_contexts (...)
    SnapSvc->>DB: COMMIT Transaction
    SnapSvc-->>API: SnapshotBundle (with RoomResolutionResult)
    API-->>Client: 201 Created (SeatMapSnapshotApiResponse)
```

### 7.2 Schedule Resolution Invariants
1. **Network Calls Outside DB Transactions:** Querying the schedule or fetching the seatmap must occur **strictly before** opening the PostgreSQL transaction. Database locks must never be held during HTTP calls to CGV.
2. **Cinema Identity Validation:** When resolving `session_id` against the schedule, the returned `session.cinema_id` (or parent cinema ID) must match the requested `cinema_id`. If a mismatch is detected, resolution halts with `UNRESOLVED` or raises validation error.
3. **Read-Only GET Guarantees:** All `GET /api/v1/seatmap-snapshots/{id}` and `GET /api/v1/seatmap-snapshots/latest` endpoints must load `SnapshotRoomContextRecord` strictly from the local database. **GET endpoints must NEVER invoke CGV APIs.**

### 7.3 Historical Immutability Guarantee
When a snapshot is created:
1. `snapshot_room_contexts` stores:
   - `resolved_room_id`: The exact room matched at that moment.
   - `resolved_model_version_id`: The exact 3D model version active at that moment (`RoomModelPublicationRecord.model_version_id`).
   - `publication_id`: The foreign key to the publication record in effect.
2. **Subsequent Operations Cannot Alter History:**
   - If a new model version $v2$ is published tomorrow, existing snapshots retain version $v1$.
   - If an admin corrects a room mapping tomorrow, existing snapshots created yesterday retain their original context.
   - A mapping change affects only **future** snapshots.

---

## 8. Manual Mapping & Administrative Verification Workflow

In real-world cinema operations, automated matching will encounter unmapped or renamed rooms. An administrative workflow is required to govern label-to-room mappings.

### 8.1 Administrative Lifecycle Operations

```mermaid
stateDiagram-v2
    [*] --> UNRESOLVED: New label detected from CGV schedule
    UNRESOLVED --> CANDIDATE: System suggests candidate room (fuzzy match / prefix match)
    UNRESOLVED --> CONFLICT: Label matches conflicting attributes
    
    CANDIDATE --> VERIFIED_MAPPING: Admin confirms mapping (records verified_by, verified_at)
    UNRESOLVED --> VERIFIED_MAPPING: Admin manually selects room
    
    VERIFIED_MAPPING --> DEPRECATED: CGV permanently renames room / room decommissioned
    VERIFIED_MAPPING --> CONFLICT: New upstream metadata contradicts verified room
    CONFLICT --> VERIFIED_MAPPING: Admin resolves conflict
```

### 8.2 Operational Responsibilities & Audit Logging

1. **Unresolved Discovery:**
   - Background workers or snapshot queries identify snapshots where `resolution_status = 'UNRESOLVED'`.
   - Distinct unmapped labels are grouped by `(cinema_id, cgv_room_label)`.
2. **Candidate Suggestion Engine:**
   - For an unmapped label, the system computes similarity metrics against registered rooms in that cinema:
     - Exact number match: e.g. `"Rạp 3"` has number `3`, candidate is room with code `"cin-03"`.
     - Seat count comparison: compare `remaining_seats + booked` against `cinema_rooms.total_physical_seats`.
   - Suggestions are displayed to admins as **candidates only**; they are **never applied automatically**.
3. **Manual Confirmation Contract:**
   - Admin submits `POST /api/v1/admin/cinemas/{cinema_id}/room-mappings`.
   - Payload specifies `raw_cgv_room_label`, `room_id`, and `notes`.
   - The service records `mapping_type = 'MANUAL_VERIFIED'`, `verified_by = admin_user_id`, `verified_at = utc_now`.
   - If an existing active mapping existed for that label, the transaction deprecates the old mapping and logs the revision.

---

## 9. Database & Schema Strategy

### 9.1 Schema Gap Analysis: Why Existing `cinema_rooms` Is Insufficient
In `0003_create_room_registry_tables`, `cinema_rooms` has:
```sql
CONSTRAINT uq_cinema_rooms_cinema_cgv_label UNIQUE (cinema_id, cgv_room_label)
```
This design has fatal limitations:
1. It forbids multiple upstream aliases for the same physical room (e.g. `"Cinema 1"` and `"Phòng chiếu 1"` cannot both point to `cin-1`).
2. It provides no fields for provenance (`verified_by`, `verified_at`, `mapping_type`).
3. An update to `cgv_room_label` mutates the entity rather than adding an auditable mapping history.

### 9.2 Proposed Schema Extension: `cgv_room_mappings` Table
We propose creating a dedicated child mapping table `cgv_room_mappings` via Alembic migration `0004_create_cgv_room_mappings_table`.

```sql
-- DDL Specification for Migration 0004
CREATE TABLE cgv_room_mappings (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    cinema_id VARCHAR(64) NOT NULL,
    raw_cgv_room_label VARCHAR(128) NOT NULL,
    normalized_cgv_room_label VARCHAR(128) NOT NULL,
    room_id UUID NOT NULL,
    mapping_type VARCHAR(32) NOT NULL DEFAULT 'EXACT_AUTO',
    status VARCHAR(32) NOT NULL DEFAULT 'ACTIVE',
    confidence_score DOUBLE PRECISION NOT NULL DEFAULT 1.0,
    verified_by VARCHAR(128) NULL,
    verified_at TIMESTAMPTZ NULL,
    notes TEXT NULL,
    metadata_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    CONSTRAINT fk_cgv_room_mappings_room_id 
        FOREIGN KEY (room_id) REFERENCES cinema_rooms(id) ON DELETE RESTRICT,
    CONSTRAINT ck_cgv_room_mappings_type 
        CHECK (mapping_type IN ('EXACT_AUTO', 'MANUAL_VERIFIED', 'ALIAS', 'SYSTEM_MIGRATED')),
    CONSTRAINT ck_cgv_room_mappings_status 
        CHECK (status IN ('ACTIVE', 'CONFLICT', 'DEPRECATED', 'SUSPENDED')),
    CONSTRAINT ck_cgv_room_mappings_confidence 
        CHECK (confidence_score >= 0.0 AND confidence_score <= 1.0)
);

-- Active uniqueness: Only one active mapping per normalized label per cinema
CREATE UNIQUE INDEX uq_cgv_room_mappings_active_label 
    ON cgv_room_mappings (cinema_id, normalized_cgv_room_label) 
    WHERE status = 'ACTIVE';

-- Lookup indices
CREATE INDEX ix_cgv_room_mappings_room_id ON cgv_room_mappings (room_id);
CREATE INDEX ix_cgv_room_mappings_cinema_status ON cgv_room_mappings (cinema_id, status);
```

### 9.3 Migration & Backwards Compatibility Plan
1. **Forward Migration (`upgrade`):**
   - Create `cgv_room_mappings` table and indices.
   - Seed `cgv_room_mappings` by inserting a row for every existing `cinema_rooms` record:
     ```sql
     INSERT INTO cgv_room_mappings (cinema_id, raw_cgv_room_label, normalized_cgv_room_label, room_id, mapping_type, status, confidence_score, created_at, updated_at)
     SELECT cinema_id, cgv_room_label, lower(regexp_replace(trim(cgv_room_label), '\s+', ' ', 'g')), id, 'SYSTEM_MIGRATED', 'ACTIVE', 1.0, NOW(), NOW()
     FROM cinema_rooms;
     ```
   - Keep `cinema_rooms.cgv_room_label` as a default display reference so existing read queries continue to operate during transition.
2. **Rollback (`downgrade`):**
   - Drop table `cgv_room_mappings`. Existing `cinema_rooms` and `snapshot_room_contexts` remain completely intact.

---

## 10. Concurrency, Row-Level Locking & Data Integrity Guarantees

### 10.1 Concurrency Scenarios and Mitigation

#### Scenario A: Concurrent Snapshot Creation for Same Room
- **Issue:** Multiple users request seatmap snapshots for different sessions in the same room simultaneously.
- **Handling:** `snapshot_room_contexts` records are independent rows linked by `source_snapshot_id`.
- **Locking:** `RoomResolutionService` acquires a shared lock (`SELECT ... FOR SHARE`) on the target `cinema_rooms` and active `room_model_publications` records. Multiple readers execute concurrently without blocking.

#### Scenario B: Admin Modifies Room Mapping During Snapshot Creation
- **Issue:** An administrator updates a room mapping while a snapshot creation transaction is in-flight.
- **Handling:**
  - Admin update executes `SELECT ... FOR UPDATE` on `cgv_room_mappings` row.
  - In-flight snapshot reading with `READ COMMITTED` isolation reads either the prior active mapping or the committed new mapping.
  - Snapshot persistence completes atomically without deadlock.
  - Because `source_snapshot_id` has a unique foreign key in `snapshot_room_contexts`, each snapshot context is isolated.

#### Scenario C: Model Version Publication Switch During Snapshot Creation
- **Issue:** `PublicationService.publish_version()` deactivates $v1$ and activates $v2$ at the exact millisecond a snapshot is generated.
- **Handling:**
  - `PublicationService` updates publications inside an exclusive transaction.
  - If snapshot creation transaction reads before commit, it binds $v1$. If after commit, it binds $v2$.
  - In both cases, the snapshot records the exact `resolved_model_version_id` and `publication_id` it read. The binding is permanent and self-consistent.

---

## 11. Proposed API & Service Interfaces

### 11.1 Domain Models Extension (`src/app/services/rooms/models.py`)

```python
class RoomMappingType(str, Enum):
    EXACT_AUTO = "EXACT_AUTO"
    MANUAL_VERIFIED = "MANUAL_VERIFIED"
    ALIAS = "ALIAS"
    SYSTEM_MIGRATED = "SYSTEM_MIGRATED"


class RoomMappingStatus(str, Enum):
    ACTIVE = "ACTIVE"
    CONFLICT = "CONFLICT"
    DEPRECATED = "DEPRECATED"
    SUSPENDED = "SUSPENDED"


class CGVRoomMapping(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: UUID
    cinema_id: str
    raw_cgv_room_label: str
    normalized_cgv_room_label: str
    room_id: UUID
    mapping_type: RoomMappingType
    status: RoomMappingStatus
    confidence_score: float = 1.0
    verified_by: str | None = None
    verified_at: datetime | None = None
    notes: str | None = None
    metadata: FrozenJsonDict = Field(default_factory=lambda: FrozenJsonDict({}))
    created_at: datetime
    updated_at: datetime
```

### 11.2 Extended `RoomResolutionService` Interface

```python
class RoomResolutionService:
    """Enhanced RoomResolutionService supporting multi-tier mapping resolution."""

    async def resolve_room(
        self,
        session: AsyncSession,
        *,
        cinema_id: str,
        room_label: str | None,
        expected_screen_type: ScreenType | None = None,
    ) -> tuple[CinemaRoom | None, CGVRoomMapping | None, RoomResolutionStatus]:
        """Resolve a room label deterministically against cgv_room_mappings and cinema_rooms.

        Returns (CinemaRoom, CGVRoomMapping, Status).
        Never throws on unmapped labels; returns explicit resolution status.
        """
        ...

    async def create_snapshot_room_context(
        self,
        session: AsyncSession,
        *,
        source_snapshot_id: UUID,
        cinema_id: str,
        session_id: str,
        show_date: str,
        cgv_room_label: str | None = None,
    ) -> RoomResolutionResult:
        """Resolve and persist snapshot context. Idempotent and crash-safe."""
        ...
```

### 11.3 Admin Mapping Management Endpoints

```python
# Router: /api/v1/admin/cinemas/{cinema_id}/room-mappings

@router.get("", response_model=RoomMappingListApiResponse)
async def list_room_mappings(
    cinema_id: str,
    status: RoomMappingStatus | None = None,
    db: AsyncSession = Depends(get_db),
    admin_auth: None = Depends(verify_admin_api_key),
):
    """List all configured room mappings for a cinema."""
    ...

@router.post("", response_model=RoomMappingApiResponse, status_code=201)
async def create_room_mapping(
    cinema_id: str,
    payload: CreateRoomMappingRequest,
    db: AsyncSession = Depends(get_db),
    admin_auth: None = Depends(verify_admin_api_key),
):
    """Manually map a CGV room label to an internal cinema room with verification audit."""
    ...

@router.patch("/{mapping_id}", response_model=RoomMappingApiResponse)
async def update_room_mapping(
    cinema_id: str,
    mapping_id: UUID,
    payload: UpdateRoomMappingRequest,
    db: AsyncSession = Depends(get_db),
    admin_auth: None = Depends(verify_admin_api_key),
):
    """Update mapping status, target room, or notes."""
    ...
```

---

## 12. Comprehensive Verification & Test Matrix

The test matrix covers all functional, edge-case, and concurrency conditions. Tests are strictly segmented into Unit, Integration, and Mock CGV tests. **Live CGV tests are strictly opt-in.**

| ID | Test Category | Scenario / Description | Expected Behavior / Assertions |
| :--- | :--- | :--- | :--- |
| **TC-RES-01** | Unit | Normalization of basic labels (`"Cinema 1"`, `"Cinema 01"`, `"Phòng 1"`) | All normalize to canonical `room-num-1`. |
| **TC-RES-02** | Unit | Suffix stripping (`"Cinema 3 (2D)"`, `"Screen 2 (Lồng tiếng)"`) | Suffix removed, normalized to `room-num-3` and `room-num-2`. |
| **TC-RES-03** | Unit | Branded rooms (`"Gold Class"`, `"L'amour"`, `"IMAX Laser"`) | Normalized to `gold-class`, `lamour`, `imax-laser`. |
| **TC-RES-04** | Integration | Exact match against single active room in cinema | Returns `(room, EXACT_MATCH)`. |
| **TC-RES-05** | Integration | Same room label at different cinema IDs (`cinema_id="001"` vs `"006"`) | Matches only room in requested cinema; never crosses cinema boundaries. |
| **TC-RES-06** | Integration | Label with multiple active candidate rooms in cinema | Returns `(None, AMBIGUOUS)`. Never guesses. |
| **TC-RES-07** | Integration | Unregistered room label | Returns `(None, UNRESOLVED)`. |
| **TC-RES-08** | Integration | Null / empty room label provided | Returns `(None, UNRESOLVED)`. |
| **TC-RES-09** | Integration | Manually verified mapping exists in `cgv_room_mappings` | Returns `(room, VERIFIED_MAPPING)` and includes `verified_by`. |
| **TC-RES-10** | Integration | Manual mapping takes precedence over auto matching | Returns verified mapping target even if raw label string differs. |
| **TC-RES-11** | Integration | Upstream label change after manual mapping created | Original mapping remains stable; new label creates separate unmapped entry. |
| **TC-RES-12** | Integration | Snapshot creation with resolved room and active publication | `snapshot_room_contexts` binds `resolved_room_id`, `model_version_id`, `publication_id`. |
| **TC-RES-13** | Integration | Snapshot creation with unresolved room | Snapshot created successfully; `resolution_status = UNRESOLVED`, room foreign keys `NULL`. |
| **TC-RES-14** | Integration | Historical model preservation | Subsequent publication of $v2$ does not alter previously persisted snapshot bound to $v1$. |
| **TC-RES-15** | Integration | Concurrent snapshot creation for same room | All transactions commit cleanly with identical resolution contexts. |
| **TC-RES-16** | Integration | Read-only GET snapshot lookup | Retrieves snapshot context purely from database with 0 CGV network calls. |
| **TC-RES-17** | Live-CGV (Opt-in) | Fetch live schedule for CT Plaza and verify `session.room` presence | Verifies real CGV mobile API returns `session.room` matching expected pattern. |

---

## 13. Implementation Sprint Breakdown & Delivery Roadmap

Implementation of the physical room resolution architecture will proceed across 4 phased sub-sprints:

```mermaid
flowchart TD
    S1["Sprint 1B.3.1<br>Schema Migration & Repository<br>(0004_create_cgv_room_mappings_table)"] --> S2["Sprint 1B.3.2<br>Normalization Engine & Resolution Pipeline<br>(RoomResolutionService Enhancement)"]
    S2 --> S3["Sprint 1B.3.3<br>SnapshotService Schedule Bridging<br>(Schedule Lookup & Snapshot Auto-Binding)"]
    S3 --> S4["Sprint 1B.3.4<br>Admin Mapping API & Governance Endpoints<br>(CRUD, Conflict Detection & Audit)"]
```

1. **Sprint 1B.3.1 — Schema Migration & Room Mapping Repository:**
   - Author Alembic migration `0004_create_cgv_room_mappings_table`.
   - Implement `CGVRoomMappingRecord` ORM model and domain models.
   - Implement `RoomMappingRepository` with ACID transaction support.
2. **Sprint 1B.3.2 — Normalization Engine & Resolution Service Enhancement:**
   - Implement comprehensive Unicode Vietnamese normalizer with regex tokenizers.
   - Upgrade `RoomResolutionService` to query `cgv_room_mappings` and `cinema_rooms`.
   - Implement conflict and ambiguity detection logic.
3. **Sprint 1B.3.3 — SnapshotService Schedule Bridging:**
   - Extend `CreateSeatMapSnapshotRequest` to optionally accept `cgv_room_label`.
   - Implement schedule session room lookup helper in `SnapshotService` for autonomous discovery.
   - Update integration tests verifying automatic resolution on snapshot creation.
4. **Sprint 1B.3.4 — Administrative Mapping API & Verification Endpoints:**
   - Implement administrative endpoints for mapping review, creation, and deprecation.
   - Secure endpoints using `verify_admin_api_key`.
   - Comprehensive test suite execution (targeting $> 95\%$ test coverage).

---

## 14. Risk Analysis, Architectural Trade-Offs & Unresolved Questions

### 14.1 Risk Analysis & Mitigations

| Risk | Impact | Likelihood | Mitigation Strategy |
| :--- | :--- | :--- | :--- |
| **CGV Schedule Rate Limiting during Autonomous Lookup** | Slows down snapshot creation if schedule is fetched per snapshot. | Medium | Implement an in-memory/TTL schedule cache keyed by `(cinema_id, show_date)`. Since showtimes change infrequently during a day, a 5-minute cache eliminates 95% of schedule fetches. |
| **Auditorium Renumbering by Cinema Operator** | Mappings point to outdated physical room layout. | Low | Admin conflict detection compares physical seat count against seatmap total. Discrepancy $> 15\%$ automatically triggers `CONFLICT` status. |
| **Accidental Global Room Resolution** | Mapping Room 1 at Cinema A to Room 1 at Cinema B. | Critical | Strict database foreign key and compound unique index `(cinema_id, normalized_cgv_room_label)`. The query interface mandates `cinema_id` on all calls. |
| **Downtime of CGV Schedule API** | Snapshot creation cannot look up room name if omitted by client. | Low | Graceful degradation: Snapshot creation succeeds with 2D pricing; room context is marked `UNRESOLVED` rather than failing the entire request. |

### 14.2 Key Architectural Decisions (ADRs)
- **ADR 1: Introduce Dedicated `cgv_room_mappings` Table (Accepted):** Decouples physical room records from volatile external naming, enabling multi-label aliasing and administrative audit provenance.
- **ADR 2: Two-Tier Room Discovery in `SnapshotService` (Accepted):** Allows API clients to pass `cgv_room_label` if known from showtimes, with fallback to schedule cache lookup if absent.
- **ADR 3: Zero Guesswork Resolution (Accepted):** Under any ambiguity or missing data, resolution evaluates strictly to `AMBIGUOUS` or `UNRESOLVED`. Never default to a random room.

### 14.3 Unresolved Questions for User Alignment
1. **Schedule Caching Strategy:** Should the schedule lookup in `SnapshotService` cache responses in memory (e.g., 5-minute TTL) or query the database for a recently persisted showtime catalog? *(Recommended: In-memory TTL cache with fallback to adapter fetch).*
2. **Admin Authentication Evolution:** Sprint 1B.3 proposed using `X-Admin-Api-Key` consistent with Sprint 1B.2.5. When should full JWT/OAuth2 RBAC be scheduled? *(Recommended: Post-Sprint 1B completion, before production customer rollout).*
