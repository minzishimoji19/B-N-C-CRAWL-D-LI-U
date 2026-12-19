# SPRINT 2.1 — FRONTEND VIEWER ARCHITECTURE REVIEW REPORT

**Project:** CGV 3D Booking Assistance Platform  
**Sprint:** 2.1 — Frontend 3D Viewer Architecture & Technical Design  
**Date:** 2026-11-23  
**Review Status:** COMPLETE — READY FOR SPRINT 2.2 IMPLEMENTATION  
**Mode:** Read-Only Inspection & Architecture Design (Zero Code or Database Changes)  

---

## 1. Files Inspected

To ensure the Sprint 2.1 frontend architecture aligns 100% with the actual implemented backend rather than assumptions, the following repository files were inspected directly:

| Category | File Path | Purpose of Inspection |
| :--- | :--- | :--- |
| **Workspace & Config** | `cgv-mcp/pyproject.toml`, `cgv-mcp/.env.example`, `cgv-mcp/src/app/core/config.py`, `cgv-mcp/src/app/main.py` | Verified existing project layout, confirmed no frontend directory exists yet, verified `API_V1_PREFIX = "/api/v1"`, `CORS_ORIGINS = "http://localhost:5173,http://127.0.0.1:5173"`, and `ASSET_CAPABILITY_TTL_SECONDS = 3600`. |
| **Viewer API Contract & Service** | `cgv-mcp/src/app/schemas/viewer.py`, `cgv-mcp/src/app/services/viewer_service.py`, `cgv-mcp/docs/SPRINT_1B_4_3D_VIEWER_API_CONTRACT.md`, `cgv-mcp/docs/SPRINT_1B_4_POST_IMPLEMENTATION_AUDIT_REPORT.md` | Verified exact Pydantic fields, nullability, enum values, coordinate system defaults, Sweet Box `seat_identities` vs `seat_ids`, and deterministic sorting in `ViewerData`. |
| **Snapshot Schemas & Routes** | `cgv-mcp/src/app/schemas/seatmap_snapshots.py`, `cgv-mcp/src/app/api/routes/seatmap_snapshots.py` | Verified `CreateSeatMapSnapshotRequest`, `SeatMapSnapshotData`, `SeatRowSchema`, `SeatPositionSchema`, and `Cache-Control: no-store` / `Referrer-Policy: no-referrer` headers on `GET /api/v1/seatmap-snapshots/{snapshot_id}/viewer`. |
| **Catalog & Showtime APIs** | `cgv-mcp/src/app/schemas/catalog.py`, `cgv-mcp/src/app/api/routes/cinemas.py`, `cgv-mcp/src/app/api/routes/movies.py`, `cgv-mcp/src/app/api/routes/showtimes.py` | Verified `CinemaSchema`, `MovieSchema`, `ShowtimeSchema`, date format conversion (`YYYY-MM-DD`), and movie SKU query semantics. |
| **Asset Delivery & Error Handling** | `cgv-mcp/src/app/api/routes/room_assets.py`, `cgv-mcp/src/app/assets/delivery.py`, `cgv-mcp/src/app/api/errors.py`, `cgv-mcp/src/app/schemas/common.py` | Verified `GET /api/v1/assets/room-model-versions/{version_id}?token=...` streaming headers (`ETag`, `Accept-Ranges: bytes`, `Cache-Control: private, max-age=3600, immutable`), HTTP range support (`206 Partial Content`), and exact error codes (`CAPABILITY_TOKEN_EXPIRED`, `CAPABILITY_TOKEN_INVALID`, `SNAPSHOT_NOT_FOUND`, etc.). |
| **Domain & Normalized Models** | `cgv-mcp/src/app/integrations/cgv/normalized_models.py`, `cgv-mcp/src/app/services/rooms/models.py`, `cgv-mcp/src/app/services/pricing/models.py` | Verified enum literals (`NormalizedSeatType`, `NormalizedSeatStatus`, `SeatIdentitySource`, `ScreenType`, `ModelVersionStatus`, `RoomResolutionStatus`, `MappingConfidence`, `PricingModel`). |

---

## 2. Existing Frontend & Backend Structure Assessment

### 2.1 Frontend Directory Status
- **Observation:** No frontend directory, `package.json`, or Vite configuration exists anywhere in `c:\Users\anhsp\OneDrive\Desktop\ĐẶT VÉ 3D` or `c:\Users\anhsp\OneDrive\Desktop\ĐẶT VÉ 3D\cgv-mcp`.
- **Recommendation:** Create the frontend application at `cgv-mcp/frontend/` in **Sprint 2.2**. Keeping `frontend/` inside the `cgv-mcp` repository root allows atomic commits across backend contract docs and frontend TypeScript DTOs while keeping Python (`src/`, `tests/`, `alembic/`) and Node/Vite (`frontend/`) cleanly isolated.

### 2.2 Backend Readiness & CORS Compatibility
- `src/app/core/config.py` (line 21) already sets `CORS_ORIGINS: str = "http://localhost:5173,http://127.0.0.1:5173"`, and `src/app/main.py` (lines 82–88) registers `CORSMiddleware` allowing `GET, POST, PUT, PATCH, DELETE, OPTIONS` and all headers.
- Every backend API response uses the uniform `{ "data": ..., "meta": { "request_id": "..." } }` envelope and returns `X-Request-ID` in response headers.
- Every backend error response uses `{ "error": { "code": "...", "message": "..." }, "meta": { "request_id": "..." } }`.

---

## 3. Actual Viewer API Compatibility & Contract Discrepancies

A rigorous line-by-line comparison between `docs/SPRINT_1B_4_3D_VIEWER_API_CONTRACT.md` (v1.1) and the actual Python implementation (`src/app/schemas/viewer.py`, `src/app/schemas/seatmap_snapshots.py`, `src/app/services/viewer_service.py`) confirmed high overall fidelity and surfaced **five specific implementation nuances/discrepancies** that the frontend design explicitly accounts for:

### Discrepancy 1: `rows[].positions[]` (`SeatPositionSchema`) vs. Contract §5.2 Prose (`is_seat`) & `seats[]` (`ViewerSeatSchema`) Field Names
- **Contract Prose (§5.2):** Mentions that layout placeholders *"have `is_seat = false` and are never selectable (`is_selectable = false`)"*.
- **Actual Implementation (`src/app/schemas/seatmap_snapshots.py` lines 57–91):** `ViewerData.rows` reuses `SeatRowSchema` and `SeatPositionSchema` from `seatmap_snapshots.py`. There is **no `is_seat` field** on `SeatPositionSchema`; the boolean discriminator is **`is_placeholder: bool`** (`true` for aisle gaps/placeholders, `false` for real seats).
- **Field Naming Differences Between `rows[].positions[]` and `seats[]`:**
  | Concept | In `viewerData.seats[]` (`ViewerSeatSchema`) | In `viewerData.rows[].positions[]` (`SeatPositionSchema`) |
  | :--- | :--- | :--- |
  | Placeholder flag | *(Excluded from `seats[]`)* | `is_placeholder: boolean` |
  | Normalized seat identity | `seat_identity: string \| null` | `seat_id: string \| null` |
  | Raw CGV row-local seat ID | `cgv_seat_id: string \| null` | `source_seat_id: string \| null` |
  | Row label | `row_label: string` | `row: string` |
  | Display seat number | `seat_number: string` | *(Use `source_seat_id?.trim() \|\| String(column)`)* |
  | Availability status | `availability_status: NormalizedSeatStatus` | `seat_status: NormalizedSeatStatus \| null` |
  | 3D anchor & mapping status | `mapping_status`, `anchor_id`, `position`, `rotation` | *(Not present on `SeatPositionSchema`)* |
  | Unique position join key | `source_order: number` | `source_order: number` |
- **Frontend Resolution:** The frontend DTOs define distinct `ViewerSeatDto` and `SeatPositionDto` interfaces matching the exact Python classes, and `useViewerStore` builds `seatsBySourceOrder: Map<number, ViewerSeatDto>` so `SeatMap2DView` joins any non-placeholder 2D cell to its corresponding `ViewerSeatDto` in $O(1)$ time via `source_order`.

### Discrepancy 2: `SeatIdentitySource` Enum Values
- **Observation:** In `src/app/integrations/cgv/normalized_models.py` (lines 25–30), `SeatIdentitySource` defines the exact string literals `"AREACODE"`, `"FALLBACK"`, and `"UNIDENTIFIABLE"`.
- **Frontend Resolution:** `SeatIdentitySource` in `viewer.dto.ts` is typed strictly as `"AREACODE" | "FALLBACK" | "UNIDENTIFIABLE"`.

### Discrepancy 3: Relative `model.asset_url` Path Resolution
- **Observation:** `ViewerService` (`src/app/services/viewer_service.py` lines 232–235) constructs `asset_url` as a relative URL path:
  `/api/v1/assets/room-model-versions/{version.id}?token={token}`.
- **Frontend Resolution:** When running the Vite dev server or deploying the frontend on a separate origin from FastAPI, `glbAssetLoader` resolves relative `asset_url` paths against `VITE_API_BASE_URL` (after verifying the path begins with `/api/v1/assets/room-model-versions/`) before passing the URL to Three.js `GLTFLoader`.

### Discrepancy 4: Capability Token Rotation vs. Three.js `useGLTF` URL Caching
- **Observation:** `GET /api/v1/seatmap-snapshots/{snapshot_id}/viewer` returns `Cache-Control: no-store` and mints a fresh HMAC-SHA256 capability token with a new expiration timestamp on each call. Standard `@react-three/drei` `useGLTF(url)` caches assets by the full URL string (including `?token=...`), which would miss the cache on every descriptor refresh and re-download the entire GLB file.
- **Frontend Resolution:** The architecture specifies a dedicated `glbAssetLoader` service that caches parsed `GLTF` scenes in memory keyed by `${model.model_version_id}:${model.asset_sha256}` and only performs a network fetch via `model.asset_url` on a version/hash cache miss.

### Discrepancy 5: Showtime Lookup by Cinema vs. by Movie
- **Observation:** `GET /api/v1/showtimes/by-cinema/{cinema_id}?date=YYYY-MM-DD` returns all normalized showtimes for that cinema and date across all movies, including `movie_id`, `movie_sku`, `movie_title`, `room_name`, `session_id`, `start_time`, and `format_name`. Meanwhile, `GET /api/v1/showtimes/by-movie/{movie_id}?date=YYYY-MM-DD` expects the movie's `sku` (as seen in `src/app/api/routes/showtimes.py` line 106: `adapter.get_movie_schedules(sku=clean_movie_id, date=cgv_date)`).
- **Frontend Resolution:** The primary customer browse flow queries `GET /api/v1/cinemas` -> user picks a cinema and date -> queries `GET /api/v1/showtimes/by-cinema/{cinema_id}?date=YYYY-MM-DD` -> groups the returned sessions by movie on the client, and passes `showtime.room_name` as the optional diagnostic `cgv_room_label` when calling `POST /api/v1/seatmap-snapshots`. If the user filters by movie first, the frontend passes `movie.sku` to `/api/v1/showtimes/by-movie/{sku}`.

---

## 4. Key Architecture Decisions Summary

1. **Zero-Transform Shared Coordinate Root (`RoomSceneRoot`):**
   - Both static room geometry (`RoomModel`) and dynamic seats (`SeatLayer`) mount inside `<RoomSceneRoot position={[0,0,0]} rotation={[0,0,0]} scale={[1,1,1]}>`.
   - No auto-centering or bounding-box scaling is ever applied to the GLB model; instead, `ViewerCamera` frames the scene's bounding box so seat anchors remain 100% aligned with physical tiers in `MODEL_LOCAL` space (`+Y` up, `-Z` forward, meters).
2. **Quaternion `XYZW` Validation & Normalization:**
   - Although the backend validates finiteness and $0.98 \le \lVert q \rVert^2 \le 1.02$, the frontend applies `toThreeTransform()` to verify finiteness and call `.normalize()` on `new THREE.Quaternion(x, y, z, w)` before composing instance matrices.
3. **Instanced 3D Seat Rendering (`THREE.InstancedMesh`):**
   - Mapped seats are grouped by `seat_type` (`STANDARD`, `VIP`, `SWEET_BOX`) into instanced meshes with on-demand frame rendering (`frameloop="demand"`), supporting 400+ seat IMAX/Starium rooms at 60fps with minimal draw calls.
4. **Bidirectional 3D & 2D Selection Synchronization:**
   - `useViewerStore` holds transient selection state (`selectedSeatKeys`, `hoveredSeatKey`) separately from immutable server snapshot data.
   - Selecting or hovering a seat (or Sweet Box pair) in 3D immediately reflects in `SeatMap2DView` and `SelectionSummaryDrawer`, and vice versa.
5. **Atomic Sweet Box Couple Handling & Exact Integer VND Pricing:**
   - Clicking any seat with a `couple_code` looks up `sweetBoxPairsByCode.get(couple_code)`, validates that both `seat_identities` are selectable, toggles both seats atomically, and uses `pair.selling_pair_price` once—eliminating any possibility of half-pair selection or double-counted prices.
6. **Proactive & Reactive Capability Token Refresh + Log Redaction:**
   - `redactUrl()` strips `?token=...` from all client logs and error boundaries.
   - Expired capability tokens (`HTTP 401 CAPABILITY_TOKEN_EXPIRED`) trigger a single automatic refetch of `GET /api/v1/seatmap-snapshots/{snapshot_id}/viewer` (`cache: "no-store"`) to mint a fresh token for the exact same historical snapshot.

---

## 5. Risks & Implementation Recommendations for Sprint 2.2

### 5.1 Recommendations for Sprint 2.2 (Frontend Foundation)
1. **Configure Vite Proxy in `vite.config.ts`:** Proxy `/api/v1` to `http://localhost:8000` during local development while also supporting explicit `VITE_API_BASE_URL` for standalone deployments.
2. **Enforce Strict TypeScript Compiler Flags:** Enable `"strict": true`, `"noUncheckedIndexedAccess": true`, and `"exactOptionalPropertyTypes": true` in `tsconfig.json` so nullable DTO fields (`seat_identity`, `area_code`, `position`, `rotation`, `selling_price`) cannot be dereferenced unsafely.
3. **Lock Down Domain Unit Tests First:** Implement and test `selectionRules.ts` (atomic Sweet Box toggle, unmapped 2D seat selection, sold/placeholder rejection, integer VND summation) and `coordinateSystem.ts` (`toThreeTransform` quaternion validation) in Sprint 2.2 before adding R3F canvas components in Sprint 2.3.

### 5.2 Blockers Check
- **Are there any backend, database, or contract blockers before starting Sprint 2.2?**
  - **None.** The backend is complete, audited, and verified at Alembic head `0006_add_resolution_provenance_to_snapshot_room_contexts` with 259 passing tests. Sprint 2.2 can begin immediately.
