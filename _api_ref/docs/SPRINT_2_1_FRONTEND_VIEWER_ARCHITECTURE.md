# SPRINT 2.1 — FRONTEND 3D VIEWER ARCHITECTURE & TECHNICAL DESIGN

**Project:** CGV 3D Booking Assistance Platform  
**Sprint:** 2.1 — Frontend Viewer Architecture & Technical Design  
**Status:** APPROVED TECHNICAL DESIGN (DESIGN ONLY — NO IMPLEMENTATION)  
**Date:** 2026-11-23  
**Backend Contract Baseline:** Sprint 1B.4 Viewer API Contract v1.1 (`schema_version = 1`)  
**Target Stack:** React 19 / 18.3+, TypeScript 5.x, Vite 6.x, Three.js, React Three Fiber (R3F), Drei  

---

## 1. Architecture Overview

### 1.1 Purpose & Platform Identity
The CGV 3D Booking Assistance Platform is an **independent booking-assistance platform**, not an official CGV website or automated ticketing service. Customers explore physical cinema screening rooms in 3D (or via an integrated 2D seatmap fallback), inspect real-time seat availability and transparent delta pricing derived from persisted CGV snapshots, select their desired seats, and submit a **manual booking request** to an administrator who verifies availability and completes the purchase through their own CGV account.

### 1.2 Hybrid Digital Twin Paradigm
The frontend implements a **Hybrid Digital Twin** architecture that strictly separates static physical room geometry from dynamic showtime seat inventory:

1. **Static Physical Room Geometry (GLB Asset):**
   - Each physical screening room (`resolved_room_id`) has its own versioned, validated `.glb` 3D model representing the auditorium shell, screen curvature, acoustic wall panels, stepped tiers, stairs, and lighting fixtures.
   - Loaded on demand from the backend's capability-gated asset delivery endpoint (`GET /api/v1/assets/room-model-versions/{version_id}?token=...`).
   - Rendered by a single shared React Three Fiberrenderer pipeline across all rooms.

2. **Dynamic Seat Inventory & Anchor Binding (Viewer Descriptor):**
   - Seat identities, availability statuses (`AVAILABLE`, `SOLD`, `UNKNOWN`), seat categories (`STANDARD`, `VIP`, `SWEET_BOX`, `UNKNOWN`), Sweet Box couple pairings, and customer-facing selling prices (`original_price`, `applicable_delta`, `selling_price` in integer VND) come exclusively from the persisted snapshot descriptor (`GET /api/v1/seatmap-snapshots/{snapshot_id}/viewer`).
   - Mapped seats (`mapping_status === "MAPPED"`) carry validated 3D anchor transforms (`position: {x, y, z}`, `rotation: {x, y, z, w}`) in the GLB root node's model-local coordinate space.
   - Unmapped real seats (`mapping_status === "UNMAPPED"` or `"INVALID_IDENTITY"`) and layout placeholders (`is_placeholder === true`) are preserved in the 2D row layout grid (`rows[]`) so every available priced seat remains selectable even when 3D coverage is partial or unavailable.

### 1.3 Core Architectural Principles
- **Backend Owns All Resolution:** The frontend never queries CGV directly, never infers room mappings, never guesses active model versions, and never synthesizes 3D seat coordinates when an anchor is missing.
- **Strict Historical Snapshot Fidelity:** When viewing a `snapshot_id`, the frontend renders the exact historical snapshot, room context, and bound model version returned by the backend. It never silently substitutes a newer model version or overwrites a historical snapshot without explicit user refresh action.
- **Zero-Transform Coordinate Parity:** The GLB room mesh and the dynamic `SeatLayer` share the exact same parent coordinate origin (`MODEL_LOCAL`, right-handed, `+Y` up, `-Z` forward, meters). The frontend never applies auto-centering (`<Center>`), auto-scaling, or bounding-box normalization to the GLB model that would desynchronize room geometry from seat anchor coordinates.
- **First-Class 2D Fallback & Dual-Mode Parity:** The 2D seatmap is a core, always-available representation backed by the same immutable snapshot store and selection engine as the 3D scene. Users can switch between 3D and 2D seamlessly, especially in `3D_PARTIAL` mode where unmapped seats can only be selected in 2D.
- **Explicit Booking-Assistance Semantics:** Selected seats are client-side booking request candidates only. The UI continuously communicates that seats are **not held or reserved**, availability can change at any moment on CGV, and final confirmation requires administrator verification.

---

## 2. Technology Decisions & Rationale

| Layer | Technology Choice | Rationale |
| :--- | :--- | :--- |
| **Build Tool & Dev Server** | **Vite 6 + TypeScript 5 (Strict Mode)** | Instant HMR, native ES module bundling, strict compile-time enforcement of backend DTO contracts, and built-in `/api/v1` dev proxy support matching backend `CORS_ORIGINS` (`http://localhost:5173`). |
| **UI Framework** | **React 18.3+ / 19** | Declarative component model compatible with React Three Fiber's custom reconciler and Concurrent Suspense boundaries. |
| **3D Engine & Scene Graph** | **Three.js + React Three Fiber (`@react-three/fiber`)** | Declarative scene graph binding, automatic Three.js object lifecycle cleanup on unmount, pointer raycasting integration, and on-demand frame loop (`frameloop="demand"`) for power efficiency. |
| **3D Helpers & Controls** | **Drei (`@react-three/drei`)** | Battle-tested `CameraControls` / `OrbitControls`, `Html` overlays for lightweight seat tooltips, and `PerspectiveCamera` management. |
| **GLB Asset Loading** | **Custom `GLTFLoader` Manager with Hash-Keyed Cache** | Standard `useGLTF(asset_url)` keys its cache by the full URL string including `?token=...`. Because capability tokens rotate on every viewer descriptor fetch, a custom loader service keys the parsed `GLTF` scene cache by `${model_version_id}:${asset_sha256}` while fetching via the active tokenized `asset_url`, avoiding redundant downloads and properly handling HTTP `401 CAPABILITY_TOKEN_EXPIRED`. |
| **Routing** | **React Router v7 (or v6.28+)** | Clean URL-driven state for `/browse` and `/snapshots/:snapshotId/viewer`, enabling shareable snapshot links, browser history navigation, and deep-linking to historical snapshots. |
| **Server State & Data Fetching** | **Native `fetch` API Client + TanStack Query v5 (`@tanstack/react-query`)** | Deterministic request cancellation (`AbortSignal`), structured retry policies, `Cache-Control: no-store` alignment for viewer descriptors (`staleTime: 0`, `gcTime: 0` on tokenized URLs), and explicit mutation states for `POST /api/v1/seatmap-snapshots`. |
| **Viewer & Selection State** | **Zustand v5** | Lightweight, selector-optimized store separating transient 3D interaction state (`hoveredSeatIdentity`, `selectedSeatIdentities`, `activeViewMode`, `cameraPreset`) from immutable server-derived snapshot data without triggering full React tree re-renders during 60fps pointer hover events. |

---

## 3. Recommended Folder Structure

No `frontend/` directory exists in the workspace yet. We recommend placing the frontend application at `cgv-mcp/frontend/` inside the repository root so backend and frontend contracts remain versioned together in a single repository.

```text
cgv-mcp/
├── src/app/                              # Existing FastAPI backend (unchanged)
├── docs/                                 # Architecture & sprint reports
└── frontend/                             # Proposed in Sprint 2.2 (DO NOT CREATE IN 2.1)
    ├── index.html
    ├── package.json
    ├── tsconfig.json
    ├── vite.config.ts
    ├── .env.example
    └── src/
        ├── main.tsx                      # Application bootstrap
        ├── App.tsx                       # Root providers & router mount
        ├── app/
        │   ├── router.tsx                # Route definitions (/browse, /snapshots/:snapshotId/viewer)
        │   ├── providers.tsx             # QueryClientProvider, GlobalErrorBoundary
        │   └── config.ts                 # Validated environment config (VITE_API_BASE_URL, timeouts)
        ├── api/
        │   ├── httpClient.ts             # Fetch wrapper, X-Request-ID tracking, ErrorResponse parser
        │   ├── endpoints/
        │   │   ├── catalogApi.ts         # GET /cinemas, /movies, /showtimes/*
        │   │   ├── snapshotsApi.ts       # POST /seatmap-snapshots, GET /latest, GET /:id
        │   │   └── viewerApi.ts          # GET /seatmap-snapshots/:id/viewer
        │   └── types/
        │       ├── common.dto.ts         # ResponseMeta, ErrorDetail, ErrorResponse
        │       ├── catalog.dto.ts        # CinemaSchema, MovieSchema, ShowtimeSchema
        │       ├── snapshot.dto.ts       # CreateSeatMapSnapshotRequest, SeatMapSnapshotData, SeatRowSchema
        │       └── viewer.dto.ts         # Exact TypeScript mirror of src/app/schemas/viewer.py
        ├── domain/
        │   ├── seatIdentity.ts           # Canonical seat key resolution & Sweet Box pair lookup helpers
        │   ├── selectionRules.ts         # Pure validation functions for seat & Sweet Box pair selection
        │   ├── coordinateSystem.ts       # Quaternion XYZW validation & camera bounding-box math
        │   └── currency.ts               # Integer VND formatter (e.g., 89,000 ₫)
        ├── features/
        │   ├── catalog/                  # Cinema -> Date -> Movie -> Showtime selection flow
        │   │   ├── components/
        │   │   │   ├── CinemaSelector.tsx
        │   │   │   ├── ShowDatePicker.tsx
        │   │   │   ├── MovieShowtimeList.tsx
        │   │   │   └── LaunchViewerButton.tsx
        │   │   └── hooks/
        │   │       ├── useCinemasQuery.ts
        │   │       └── useCinemaShowtimesQuery.ts
        │   ├── viewer/                   # Core 3D + 2D Viewer Feature Module
        │   │   ├── pages/
        │   │   │   └── ViewerPage.tsx
        │   │   ├── components/
        │   │   │   ├── CinemaRoomViewer.tsx
        │   │   │   ├── ViewerHeader.tsx
        │   │   │   ├── ViewerModeSwitcher.tsx
        │   │   │   ├── PartialMappingBanner.tsx
        │   │   │   ├── FallbackNoticeBanner.tsx
        │   │   │   ├── BookingDisclaimerBanner.tsx
        │   │   │   ├── SeatLegend.tsx
        │   │   │   ├── SeatTooltip.tsx
        │   │   │   ├── SelectionSummaryDrawer.tsx
        │   │   │   ├── ViewerLoadingState.tsx
        │   │   │   └── ViewerErrorState.tsx
        │   │   ├── canvas3d/
        │   │   │   ├── ViewerCanvas.tsx
        │   │   │   ├── WebGLContextGuard.tsx
        │   │   │   ├── RoomSceneRoot.tsx
        │   │   │   ├── RoomModel.tsx
        │   │   │   ├── RoomLighting.tsx
        │   │   │   ├── ViewerCamera.tsx
        │   │   │   ├── ViewerControls.tsx
        │   │   │   ├── SeatLayer.tsx
        │   │   │   ├── SeatInstanceGroup.tsx
        │   │   │   ├── SweetBoxCoupleConnectors.tsx
        │   │   │   └── ScreenSightlineHelper.tsx
        │   │   ├── fallback2d/
        │   │   │   ├── SeatMap2DView.tsx
        │   │   │   ├── SeatRow2D.tsx
        │   │   │   ├── SeatCell2D.tsx
        │   │   │   └── PlaceholderCell2D.tsx
        │   │   ├── services/
        │   │   │   └── glbAssetLoader.ts # Token-aware GLTFLoader + SHA256 memory cache + disposal
        │   │   ├── store/
        │   │   │   └── useViewerStore.ts # Zustand store for transient UI & selection state
        │   │   └── hooks/
        │   │       ├── useViewerDescriptor.ts
        │   │       ├── useRoomGlbAsset.ts
        │   │       └── useSeatSelection.ts
        │   └── booking-request/          # Read-only booking request summary / export for admin
        │       └── components/
        │           └── BookingRequestModal.tsx
        └── shared/
            ├── components/
            │   ├── ErrorBoundary.tsx
            │   ├── Badge.tsx
            │   └── Spinner.tsx
            └── utils/
                └── redactUrl.ts          # Strips ?token=... before any client error reporting
```

### 3.1 Configuration & Environment Variables (`.env.example`)
```ini
# Base origin for FastAPI backend (empty string when using Vite dev proxy)
VITE_API_BASE_URL=http://localhost:8000

# API v1 path prefix matching backend Settings.API_V1_PREFIX
VITE_API_V1_PREFIX=/api/v1

# Request timeout in milliseconds for snapshot creation (involves upstream CGV fetch)
VITE_SNAPSHOT_CREATE_TIMEOUT_MS=15000

# Request timeout in milliseconds for read-only viewer descriptor & GLB download
VITE_VIEWER_READ_TIMEOUT_MS=10000
VITE_GLB_LOAD_TIMEOUT_MS=30000

# Maximum number of seats selectable in a single booking assistance request
VITE_MAX_SELECTED_SEATS=8
```

---

## 4. 3D Viewer Component Architecture & Boundaries

### 4.1 Component Responsibility Matrix

| Component | Layer | Responsibility & Strict Boundary |
| :--- | :--- | :--- |
| **`ViewerPage`** | Route Page | Reads `:snapshotId` from URL params, orchestrates `useViewerDescriptor(snapshotId)`, initializes the normalized lookup tables in `useViewerStore`, and renders page-level loading, 404/error states, or `CinemaRoomViewer`. |
| **`CinemaRoomViewer`** | Feature Container | Top-level workspace layout combining `ViewerHeader`, `BookingDisclaimerBanner`, `ViewerModeSwitcher`, the main viewport (`ViewerCanvas` for 3D or `SeatMap2DView` for 2D, or split/minimap view), `SeatLegend`, and `SelectionSummaryDrawer`. |
| **`ViewerModeSwitcher`** | UI Control | Displays current `render_mode` (`3D`, `3D_PARTIAL`, `2D_FALLBACK`) and allows the user to toggle active view mode between `3D_VIEW` and `2D_VIEW` whenever `model.model_available === true` and WebGL is healthy. Locks to `2D_VIEW` when `model_available === false` or WebGL fails. |
| **`ViewerCanvas`** | R3F Root | Mounts the React Three Fiber `<Canvas>` with `frameloop="demand"`, wraps it in a `WebGLContextGuard` and React ErrorBoundary, attaches canvas-level `onPointerMissed` (to clear hover/focus), and hosts `RoomSceneRoot`. |
| **`RoomSceneRoot`** | 3D Coordinate Root | Single `<group position={[0, 0, 0]} rotation={[0, 0, 0]} scale={[1, 1, 1]}>` parent containing **both** `RoomModel` and `SeatLayer`. Guarantees that static room geometry and dynamic seat anchors share the exact `MODEL_LOCAL` coordinate space with zero relative offset. |
| **`RoomModel`** | 3D Static Geometry | Renders the loaded GLB scene clone (`<primitive object={gltfScene} />`). Purely visual/structural; disables pointer raycasting on non-occluding decorative meshes and **never** mutates position, rotation, or scale. |
| **`RoomLighting`** | 3D Environment | Provides balanced cinema lighting (hemisphere ambient fill, directional key lights, and subtle screen-bounce fill light) without expensive real-time shadow maps on hundreds of seat meshes. |
| **`ViewerCamera`** | 3D Camera | Configures the default `PerspectiveCamera` (`fov: 50`, `near: 0.1`, `far: 150`) and animates camera transitions between **Overview Mode** (auditorium-wide framing) and **Focused Seat-Selection Mode** (elevated angle or seat-to-screen preview). |
| **`ViewerControls`** | 3D Navigation | Wraps Drei `CameraControls` / `OrbitControls` with auditorium-safe polar angle limits (preventing camera from clipping under the floor), pan bounds, and smooth damping. |
| **`SeatLayer`** | 3D Dynamic Inventory | Receives the filtered list of mapped seats (`mapping_status === "MAPPED"` with non-null `position` and `rotation`). Partitions seats by visual geometry archetype (`STANDARD`, `VIP`, `SWEET_BOX`) and delegates to `SeatInstanceGroup` / `SeatMesh` and `SweetBoxCoupleConnectors`. |
| **`SeatInstanceGroup` / `SeatMesh`** | 3D Seat Primitives | Applies each seat's `position` (`Vec3Schema`) and `rotation` (`QuaternionSchema` XYZW) in model-local meters. Computes material color from authoritative `availability_status`, `is_selectable`, `seat_type`, and transient `isSelected` / `isHovered` store flags. Handles pointer hover and click events. |
| **`SeatTooltip`** | Floating UI / Overlay | Renders seat label (`row_label` + `seat_number`), category badge (`seat_type`), availability status, Sweet Box pair badge (`couple_code`), and integer VND price breakdown (`original_price` + `applicable_delta` = `selling_price` or `selling_pair_price`). Rendered as a screen-space HUD or anchored Drei `<Html>` portal. |
| **`SeatMap2DView`** | 2D Fallback & Companion | Renders the complete 2D spatial auditorium grid from `viewerData.rows[]`. Preserves aisle gaps (`is_placeholder === true`), highlights unmapped seats that lack 3D anchors (`mapping_status !== "MAPPED"`), enforces identical Sweet Box pairing rules, and shares the exact same selection state as the 3D scene. |
| **`SelectionSummaryDrawer`** | Booking Request UI | Displays selected seats and Sweet Box pairs, calculates total request price in integer VND (using `selling_pair_price` for Sweet Box pairs and `selling_price` for individual seats without double-counting), and presents the booking-request disclaimer. |

---

## 5. Exact Backend API Integration Contract & Frontend DTOs

All frontend TypeScript DTOs mirror the exact Pydantic schemas in `src/app/schemas/viewer.py`, `src/app/schemas/seatmap_snapshots.py`, `src/app/schemas/catalog.py`, and `src/app/schemas/common.py`. No undocumented fields are assumed.

### 5.1 Common Envelope & Error DTOs (`src/api/types/common.dto.ts`)
```typescript
export interface ResponseMeta {
  readonly request_id: string;
}

export interface ApiEnvelope<T> {
  readonly data: T;
  readonly meta: ResponseMeta;
}

export interface ErrorDetail {
  readonly code: string;
  readonly message: string;
}

export interface ErrorResponse {
  readonly error: ErrorDetail;
  readonly meta: ResponseMeta;
}
```

### 5.2 Catalog & Showtime DTOs (`src/api/types/catalog.dto.ts`)
```typescript
export interface CinemaSpecialDto {
  readonly id: number;
  readonly code: string;
  readonly title: string | null;
  readonly small_image: string;
  readonly main_image: string;
}

export interface CinemaDto {
  readonly cinema_id: string;
  readonly cinema_code: string;
  readonly cinema_name: string;
  readonly address: string;
  readonly city: string;
  readonly latitude: string;
  readonly longitude: string;
  readonly is_gerp: boolean;
  readonly specials: readonly CinemaSpecialDto[];
}

export interface MovieDto {
  readonly movie_id: string;
  readonly sku: string;
  readonly title: string;
  readonly thumbnail: string;
  readonly release_date: string | null;
  readonly trailer: string | null;
  readonly category_id: number;
  readonly category: string;
  readonly rating_code: string;
  readonly rating_icon: string;
  readonly duration_minutes: number;
  readonly is_booking: boolean;
  readonly is_sneakshow: boolean;
  readonly is_new: boolean;
  readonly showing_date: string;
  readonly codes: string;
}

export interface ShowtimeDto {
  readonly session_id: string;
  readonly cinema_id: string;
  readonly cinema_name: string | null;
  readonly city: string | null;
  readonly movie_id: string | null;
  readonly movie_sku: string | null;
  readonly movie_title: string | null;
  readonly show_date: string;         // YYYY-MM-DD
  readonly start_time: string;        // HH:mm
  readonly end_time: string;          // HH:mm
  readonly room_name: string;         // Raw CGV room label from schedule
  readonly theater: string;
  readonly format_name: string;
  readonly language_code: string;
  readonly cinema_type: string;
  readonly showing_type: string;
  readonly remaining_seats: number;
  readonly is_booking: boolean;
  readonly showing_date_time: string;
}
```

### 5.3 Viewer API Contract v1.1 DTOs (`src/api/types/viewer.dto.ts`)
```typescript
export type ViewerRenderMode = "3D" | "3D_PARTIAL" | "2D_FALLBACK";

export type ViewerFallbackReason =
  | "NONE"
  | "ROOM_UNRESOLVED"
  | "ROOM_AMBIGUOUS"
  | "ROOM_CONFLICT"
  | "MODEL_NOT_PUBLISHED"
  | "MODEL_NOT_FOUND"
  | "MODEL_NOT_VALIDATED"
  | "PUBLICATION_NOT_EFFECTIVE"
  | "ASSET_UNAVAILABLE"
  | "SEAT_MAPPING_INCOMPLETE";

export type SeatMappingCompleteness =
  | "COMPLETE"
  | "PARTIAL"
  | "EMPTY"
  | "NOT_APPLICABLE";

export type ViewerSeatMappingStatus =
  | "MAPPED"
  | "UNMAPPED"
  | "INVALID_IDENTITY";

export type SeatmapSourceStatus = "OK" | "PARTIAL_WARNINGS";

export type RoomResolutionStatus =
  | "RESOLVED"
  | "UNRESOLVED"
  | "AMBIGUOUS"
  | "UNREGISTERED"
  | "CONFLICT";

export type ScreenType =
  | "STANDARD"
  | "IMAX"
  | "4DX"
  | "GOLD_CLASS"
  | "STARIUM"
  | "LAMOUR"
  | "PREMIUM";

export type ModelVersionStatus =
  | "DRAFT"
  | "VALIDATED"
  | "REJECTED"
  | "DEPRECATED";

export type AssetFormat = "GLB";

export type MappingConfidence = "VERIFIED" | "MANUAL" | "CANDIDATE";

export type NormalizedSeatType =
  | "STANDARD"
  | "VIP"
  | "SWEET_BOX"
  | "UNKNOWN";

export type NormalizedSeatStatus = "AVAILABLE" | "SOLD" | "UNKNOWN";

export type SeatIdentitySource =
  | "AREACODE"
  | "FALLBACK"
  | "UNIDENTIFIABLE";

export type PricingModel = "DELTA";

export interface Vec3Dto {
  readonly x: number;
  readonly y: number;
  readonly z: number;
}

export interface QuaternionDto {
  readonly x: number;
  readonly y: number;
  readonly z: number;
  readonly w: number;
}

export interface ViewerSnapshotDto {
  readonly snapshot_id: string;
  readonly pricing_snapshot_id: string;
  readonly cinema_id: string;
  readonly session_id: string;
  readonly show_date: string;
  readonly captured_at: string;
  readonly pricing_calculated_at: string;
  readonly pricing_version: number;
  readonly pricing_model: PricingModel;
  readonly currency: string;
  readonly seatmap_source_status: SeatmapSourceStatus;
}

export interface ViewerRoomContextDto {
  readonly resolution_status: RoomResolutionStatus;
  readonly resolved_room_id: string | null;
  readonly room_display_name: string | null;
  readonly room_label: string | null;
  readonly screen_type: ScreenType | null;
  readonly resolution_warning: string | null;
}

export interface ViewerModelDto {
  readonly model_available: boolean;
  readonly room_model_id: string | null;
  readonly model_version_id: string | null;
  readonly publication_id: string | null;
  readonly model_status: ModelVersionStatus | null;
  readonly model_version_number: number | null;
  readonly asset_url: string | null;
  readonly asset_token_expires_at: string | null;
  readonly asset_sha256: string | null;
  readonly asset_size_bytes: number | null;
  readonly asset_format: AssetFormat | null;
}

export interface ViewerCoordinateSystemDto {
  readonly handedness: string;              // "RIGHT_HANDED"
  readonly up_axis: string;                 // "+Y"
  readonly forward_axis: string;            // "-Z"
  readonly position_unit: string;           // "METERS"
  readonly rotation_representation: string; // "UNIT_QUATERNION_XYZW"
  readonly coordinate_space: string;        // "MODEL_LOCAL"
  readonly origin_convention: string;       // "SCREEN_BOTTOM_CENTER"
  readonly stored_metadata: Record<string, unknown>;
}

export interface ViewerFallbackDto {
  readonly render_mode: ViewerRenderMode;
  readonly fallback_reason: ViewerFallbackReason;
  readonly mapping_completeness: SeatMappingCompleteness;
  readonly total_real_seats: number;
  readonly mapped_seat_count: number;
  readonly unmapped_seat_count: number;
}

export interface ViewerSeatDto {
  readonly seat_identity: string | null;
  readonly identity_source: SeatIdentitySource | null;
  readonly cgv_seat_id: string | null;
  readonly area_code: string | null;
  readonly row_label: string;
  readonly seat_number: string;
  readonly column: number;
  readonly source_order: number;
  readonly seat_type: NormalizedSeatType | null;
  readonly availability_status: NormalizedSeatStatus;
  readonly is_priced: boolean;
  readonly is_selectable: boolean;
  readonly original_price: number | null;
  readonly applicable_delta: number | null;
  readonly selling_price: number | null;
  readonly currency: string;
  readonly couple_code: string | null;
  readonly color_hex: string | null;
  readonly mapping_status: ViewerSeatMappingStatus;
  readonly mapping_confidence: MappingConfidence | null;
  readonly anchor_id: string | null;
  readonly anchor_key: string | null;
  readonly position: Vec3Dto | null;
  readonly rotation: QuaternionDto | null;
}

export interface ViewerSweetBoxPairDto {
  readonly couple_code: string;
  readonly seat_ids: readonly [string, string];
  readonly seat_identities: readonly [string, string];
  readonly original_pair_price: number;
  readonly pair_delta: number;
  readonly selling_pair_price: number;
  readonly currency: string;
  readonly mapped_seat_count: number;
  readonly all_seats_mapped: boolean;
}

/**
 * NOTE: Matches backend SeatPositionSchema (src/app/schemas/seatmap_snapshots.py).
 * Uses `is_placeholder`, `row`, `seat_id`, `source_seat_id`, and `seat_status`.
 */
export interface SeatPositionDto {
  readonly is_placeholder: boolean;
  readonly row: string;
  readonly column: number;
  readonly source_order: number;
  readonly seat_id: string | null;
  readonly identity_source: SeatIdentitySource | null;
  readonly is_valid_seat: boolean;
  readonly source_seat_id: string | null;
  readonly area_code: string | null;
  readonly area_number: string | null;
  readonly seat_type: NormalizedSeatType | null;
  readonly source_seat_type: string | null;
  readonly seat_status: NormalizedSeatStatus | null;
  readonly source_status: string | null;
  readonly is_priced: boolean;
  readonly is_selectable: boolean;
  readonly original_price: number | null;
  readonly real_price: number | null;
  readonly source_price: number | null;
  readonly source_real_price: number | null;
  readonly applicable_delta: number | null;
  readonly selling_price: number | null;
  readonly currency: string | null;
  readonly pricing_version: number | null;
  readonly pricing_model: PricingModel | null;
  readonly pricing_calculated_at: string | null;
  readonly couple_code: string | null;
  readonly combo: number | null;
  readonly color_hex: string | null;
}

export interface SeatRowDto {
  readonly row_label: string;
  readonly row_index: number;
  readonly positions: readonly SeatPositionDto[];
}

export interface ViewerDataDto {
  readonly schema_version: number; // 1
  readonly snapshot: ViewerSnapshotDto;
  readonly room_context: ViewerRoomContextDto;
  readonly model: ViewerModelDto;
  readonly coordinate_system: ViewerCoordinateSystemDto;
  readonly fallback: ViewerFallbackDto;
  readonly seats: readonly ViewerSeatDto[];
  readonly sweet_box_pairs: readonly ViewerSweetBoxPairDto[];
  readonly rows: readonly SeatRowDto[];
}

export type ViewerApiResponseDto = ApiEnvelope<ViewerDataDto>;
```

### 5.4 Data Flow, Loading, Retry, Timeout & Cancellation Policy

1. **Step 1–3 (Browse & Showtime Selection):**
   - User selects a Cinema (`GET /api/v1/cinemas`) and a Date (`YYYY-MM-DD`).
   - Frontend fetches `GET /api/v1/showtimes/by-cinema/{cinema_id}?date={YYYY-MM-DD}` (or by movie via `GET /api/v1/movies` + `GET /api/v1/showtimes/by-movie/{sku}?date={YYYY-MM-DD}`).
   - Showtimes are grouped by movie (`movie_title`, `movie_id`) and format (`format_name`, `cinema_type`, `room_name`).
2. **Step 4–5 (Snapshot Acquisition):**
   - When the user clicks a showtime session (`session_id`), the frontend executes `POST /api/v1/seatmap-snapshots` with body:
     ```json
     {
       "cinema_id": "006",
       "session_id": "1001",
       "show_date": "2026-11-23",
       "cgv_room_label": "Cinema 1"
     }
     ```
   - **Timeout & Retry Policy:** `POST /api/v1/seatmap-snapshots` uses a 15-second timeout (`AbortSignal.timeout(15000)`) and **0 automatic retries** (to prevent hammering upstream CGV on transient failures). If `POST` fails with `502`/`503` (upstream CGV temporarily unreachable), the UI offers two explicit user actions: *"Retry Live Fetch"* or *"Load Latest Saved Snapshot"* (`GET /api/v1/seatmap-snapshots/latest?cinema_id=...&session_id=...&show_date=...`).
   - On success (`201 Created`), the frontend extracts `data.source_snapshot_id` and navigates to `/snapshots/${source_snapshot_id}/viewer`.
3. **Step 6–7 (Viewer Descriptor Fetch):**
   - `ViewerPage` fetches `GET /api/v1/seatmap-snapshots/${snapshotId}/viewer` with `cache: "no-store"` and an `AbortController` tied to component unmount / `:snapshotId` change.
   - Verifies `data.schema_version === 1`. If `schema_version` is unsupported, renders `ViewerErrorState` (`UNSUPPORTED_SCHEMA_VERSION`).
4. **Step 8–10 (GLB Asset Loading, Seat Anchor Binding & Fallback):**
   - If `data.model.model_available === true` and `data.model.asset_url !== null`:
     - Resolves `asset_url` against `VITE_API_BASE_URL` if relative.
     - Checks the in-memory `GlbAssetCache` by key `${model.model_version_id}:${model.asset_sha256}`.
     - On cache miss, downloads the `.glb` binary with streaming progress events (`onProgress`), parses via Three.js `GLTFLoader`, and mounts the scene.
     - If the token expired (`HTTP 401` with `error.code === "CAPABILITY_TOKEN_EXPIRED"`), triggers a **single automatic viewer descriptor refetch** to obtain a fresh token for the same `snapshot_id`, then retries the GLB download once.
     - If GLB download or parsing fails with any other error (`403`, `404`, `409 ASSET_INTEGRITY_ERROR`, `503`, or corrupt GLB buffer), records a `clientRuntimeFallback = "CLIENT_GLB_LOAD_FAILED"` and transitions the active view to `2D_VIEW` without losing seat selection or pricing data.

---

## 6. Viewer State Management Design

### 6.1 Strict Separation of Server State vs. Transient UI State

```typescript
export type ActiveViewMode = "3D_VIEW" | "2D_VIEW";
export type CameraPreset = "OVERVIEW" | "SEAT_FOCUS" | "SCREEN_PREVIEW";

export type ClientRuntimeErrorCode =
  | "NONE"
  | "WEBGL_UNSUPPORTED"
  | "WEBGL_CONTEXT_LOST"
  | "GLB_DOWNLOAD_FAILED"
  | "GLB_PARSE_FAILED"
  | "TOKEN_REFRESH_FAILED";

export interface NormalizedViewerLookup {
  /** Keyed by canonical seat key (seat_identity when non-null, else `order:${source_order}`) */
  readonly seatsByKey: ReadonlyMap<string, ViewerSeatDto>;
  /** Keyed by source_order for O(1) cross-referencing between 2D SeatPositionDto and ViewerSeatDto */
  readonly seatsBySourceOrder: ReadonlyMap<number, ViewerSeatDto>;
  /** Keyed by couple_code for O(1) atomic Sweet Box pair lookup */
  readonly sweetBoxPairsByCode: ReadonlyMap<string, ViewerSweetBoxPairDto>;
  /** Filtered list of seats where mapping_status === "MAPPED" and position/rotation are non-null */
  readonly mappedSeats: readonly ViewerSeatDto[];
  /** Filtered list of real seats where mapping_status !== "MAPPED" */
  readonly unmappedSeats: readonly ViewerSeatDto[];
}

export interface ViewerUiStoreState {
  // Bound snapshot identity (clears transient state when snapshotId changes)
  activeSnapshotId: string | null;

  // Rendering & Asset lifecycle state
  activeViewMode: ActiveViewMode;
  glbLoadStatus: "IDLE" | "LOADING" | "READY" | "ERROR";
  glbLoadProgressPct: number;
  clientRuntimeError: ClientRuntimeErrorCode;

  // Camera state
  cameraPreset: CameraPreset;
  focusedSeatKey: string | null;

  // Transient Seat Interaction State (NEVER mutates server availability_status!)
  hoveredSeatKey: string | null;
  selectedSeatKeys: ReadonlySet<string>;
  selectionFeedbackMessage: string | null;
}
```

### 6.2 Canonical Seat Key & 2D/3D Cross-Referencing
- Why a canonical lookup key is needed:
  - For all normal seats with an `area_code`, `seat.seat_identity` equals `seat.area_code` (`identity_source === "AREACODE"`).
  - For fallback seats without `area_code`, `seat.seat_identity` is `${row}_${col}` (`identity_source === "FALLBACK"`).
  - In the rare event of duplicate `area_code` values in a malformed upstream CGV response (as hardened in Sprint 1B.4 Audit), `source_order` is guaranteed unique per position across both `seats[]` and `rows[].positions[]`.
  - Therefore, the frontend indexes `seatsBySourceOrder: Map<number, ViewerSeatDto>` and `seatsByIdentity: Map<string, ViewerSeatDto[]>`.
  - For standard selection and Sweet Box pairing (`pair.seat_identities: [string, string]`), if a seat has a unique `seat_identity`, its canonical key is `seat_identity`. If an upstream snapshot contains duplicate `seat_identity`, the secondary key `order:${seat.source_order}` prevents collision in 2D while the duplicate is already `UNMAPPED` in 3D.

### 6.3 Atomic Sweet Box & Seat Selection Rules (`src/domain/selectionRules.ts`)
1. **Authoritative Guard:** A seat can only be selected if `seat.is_selectable === true` (which backend guarantees only when `availability_status === "AVAILABLE" && is_priced === true && !is_placeholder`).
2. **Sweet Box Atomic Pair Toggle:**
   - If the clicked seat has a non-null `couple_code`:
     - Look up the pair in `sweetBoxPairsByCode.get(seat.couple_code)`.
     - If the pair is not found in `sweet_box_pairs[]` (meaning it was an incomplete/broken pair rejected by `PricingService`), selection is blocked with a clear user message: *"This Sweet Box pair is incomplete in the upstream seatmap and cannot be selected."*
     - Verify **both** seats in `pair.seat_identities` exist and have `is_selectable === true`.
     - If not currently selected: verify adding 2 seats does not exceed `VITE_MAX_SELECTED_SEATS`. Add **both** seat identities to `selectedSeatKeys` atomically.
     - If already selected: remove **both** seat identities from `selectedSeatKeys` atomically.
   - **Hover Synchronization:** Hovering either half of a Sweet Box pair highlights **both** seats in the pair simultaneously in 3D and 2D.
3. **Price Summary Calculation (Zero Double-Counting):**
   - Partition `selectedSeatKeys` into:
     - **Selected Sweet Box Pairs:** Unique `couple_code`s present among selected seats. Sum `pair.selling_pair_price` (and `pair.original_pair_price`, `pair.pair_delta`) once per `couple_code`.
     - **Selected Individual Seats:** Selected seats where `couple_code === null`. Sum `seat.selling_price` (and `seat.original_price`, `seat.applicable_delta`).
   - Total request price = $\sum \text{pair.selling\_pair\_price} + \sum \text{individualSeat.selling\_price}$.
   - Never multiply individual Sweet Box seat prices or recalculate deltas on the frontend.

---

## 7. 3D Rendering Strategy & Coordinate Space Parity

### 7.1 Coordinate System Contract
The backend `coordinate_system` contract specifies:
- `handedness: "RIGHT_HANDED"`
- `up_axis: "+Y"`
- `forward_axis: "-Z"` (from auditorium seats looking toward the screen)
- `position_unit: "METERS"`
- `rotation_representation: "UNIT_QUATERNION_XYZW"`
- `coordinate_space: "MODEL_LOCAL"`
- `origin_convention: "SCREEN_BOTTOM_CENTER"` (default unless `stored_metadata.origin` specifies otherwise)

### 7.2 Explicit Quaternion & Position Conversion Policy
- **Three.js Compatibility:** Three.js natively uses a right-handed `+Y` up, `-Z` forward coordinate system in meters, and `THREE.Quaternion(x, y, z, w)` accepts components in `(x, y, z, w)` order—matching `UNIT_QUATERNION_XYZW` directly.
- **Explicit Normalization & Defensive Guard:**
  ```typescript
  export function toThreeTransform(
    pos: Vec3Dto,
    rot: QuaternionDto
  ): { position: THREE.Vector3; quaternion: THREE.Quaternion } | null {
    if (
      !Number.isFinite(pos.x) || !Number.isFinite(pos.y) || !Number.isFinite(pos.z) ||
      !Number.isFinite(rot.x) || !Number.isFinite(rot.y) || !Number.isFinite(rot.z) || !Number.isFinite(rot.w)
    ) {
      return null;
    }
    const normSq = rot.x * rot.x + rot.y * rot.y + rot.z * rot.z + rot.w * rot.w;
    if (normSq < 0.98 || normSq > 1.02) {
      return null;
    }
    const position = new THREE.Vector3(pos.x, pos.y, pos.z);
    // Normalize to exact unit length in IEEE-754 float precision for Three.js Matrix4.compose()
    const quaternion = new THREE.Quaternion(rot.x, rot.y, rot.z, rot.w).normalize();
    return { position, quaternion };
  }
  ```

### 7.3 Strict Zero-Offset Model Mounting Policy
> [!CAUTION]
> **NEVER** wrap `<RoomModel />` in Drei's `<Center>`, `<Bounds fit>`, or apply any normalization matrix to the loaded GLB root object.

Why: Seat Anchor coordinates `(position_x, position_y, position_z)` stored in PostgreSQL are authored in the Blender/glTF root node's `MODEL_LOCAL` space. If the frontend translates or scales the GLB mesh to center its bounding box at `(0,0,0)`, every seat anchor will be displaced from the physical risers/platforms in the 3D model.

Instead:
1. Both `<RoomModel />` and `<SeatLayer />` are direct children of `<RoomSceneRoot position={[0, 0, 0]} scale={[1, 1, 1]} />`.
2. **Camera Framing Adjusts to the Model, Never Vice Versa:** Upon GLB load (or from the bounding box of all mapped seat anchors), `ViewerCamera` computes a `THREE.Box3` of the scene and positions the **camera and OrbitControls target** relative to that bounding box while leaving the scene geometry and anchors untouched at their authored coordinates.

### 7.4 Resource Lifecycle, Disposal & WebGL Resilience
- **Memory Disposal:** When unmounting or evicting an old model version from `GlbAssetCache`, the disposal utility traverses the scene graph and calls `.dispose()` on all `BufferGeometry`, `Material`, and `Texture` instances (`map`, `normalMap`, `roughnessMap`, `metalnessMap`, `emissiveMap`, `aoMap`).
- **WebGL Context Loss Handling:** `WebGLContextGuard` attaches listeners for `webglcontextlost` and `webglcontextrestored` on the underlying HTML `<canvas>` element. If the GPU context is lost and not restored within 2 seconds (or if WebGL2/WebGL1 creation throws on startup), the store sets `clientRuntimeError = "WEBGL_CONTEXT_LOST"` and automatically switches `activeViewMode` to `"2D_VIEW"` with a non-disruptive banner.

---

## 8. Seat Visualization Strategy

### 8.1 Visual Encoding of Seat Categories & States

| Seat Category & State | 3D Geometry Archetype | Material Color / Visual Cue | Interaction Behavior |
| :--- | :--- | :--- | :--- |
| **`STANDARD` + `AVAILABLE` (`is_selectable: true`)** | Standard single cinema chair mesh (`width: ~0.52m`) | Cool Slate Blue (`#3B82F6`) | Pointer cursor; hover elevates backrest emissive glow & opens tooltip; click toggles selection. |
| **`VIP` + `AVAILABLE` (`is_selectable: true`)** | Recliner / wide VIP chair mesh (`width: ~0.58m`) with headrest accent | Warm Amber Gold (`#F59E0B`) | Pointer cursor; hover glow & tooltip; click toggles selection. |
| **`SWEET_BOX` + `AVAILABLE` (`is_selectable: true`)** | Twin-seat loveseat / couple module with shared center armrest/base connector | Rose Magenta (`#EC4899`) | Hovering either seat highlights **both** paired seats (`couple_code`); click selects/deselects both atomically. |
| **`SELECTED` (Transient Client State)** | Category geometry + upward ring/halo indicator | Emerald Green (`#10B981`) with high-contrast emissive outline | Clearly labeled *"Selected for Booking Request (Not Held)"*. Click deselects. |
| **`HOVERED` (Transient Client State)** | Category geometry + scale pulse (`1.04x` on cushion) | Brightened category tint + emissive rim | Displays `SeatTooltip` with price breakdown and row/seat number. |
| **`SOLD` (`availability_status: "SOLD"`)** | Category geometry (folded cushion if supported, else muted mesh) | Dark Charcoal (`#374151`), high roughness, low opacity/saturation | `not-allowed` cursor; click ignored; tooltip shows *"Unavailable (Sold on CGV)"*. |
| **`UNKNOWN` or `is_priced: false` (`is_selectable: false`)** | Category geometry | Muted Gray (`#4B5563`) with diagonal hatch/warning indicator in 2D | `not-allowed` cursor; click ignored; tooltip shows *"Not Selectable (Unpriced / Unknown Status)"*. |
| **`UNMAPPED` / `INVALID_IDENTITY`** | **Not rendered in 3D scene** (never fabricated at `(0,0,0)`) | Rendered in `SeatMap2DView` with a `"2D Only"` badge | Selectable in `SeatMap2DView` if `is_selectable === true`. |
| **Layout Placeholder (`is_placeholder: true`)** | **Never in `seats[]` or 3D scene** | Empty structural spacer cell in `SeatMap2DView` | Non-interactive aisle/gap (`aria-hidden="true"`). |

### 8.2 Handling Partial 3D Seat Mapping (`3D_PARTIAL`)
When `fallback.render_mode === "3D_PARTIAL"` (`fallback_reason === "SEAT_MAPPING_INCOMPLETE"`):
1. The 3D scene loads and renders the room model plus all `mapped_seat_count` mapped seats.
2. A prominent **`PartialMappingBanner`** is displayed at the top of the viewport:
   > *"3D Partial View: {mapped_seat_count} of {total_real_seats} seats have 3D positions. {unmapped_seat_count} seats are available in the 2D Seatmap."*
3. A persistent one-click button (**"Open 2D Seatmap for All {total_real_seats} Seats"**) and an optional synced 2D minimap drawer allow the customer to inspect and select any unmapped seat without losing their 3D selections.

---

## 9. Camera & Interaction Modes

| Mode | Description | Camera Pose Calculation | Sprint Target |
| :--- | :--- | :--- | :--- |
| **1. Overview Mode (Default)** | High-angle diagonal or rear-center view framing the screen and all seating tiers. | Target = centroid of mapped seat anchors (or `[0, 1.5, -6]` if `EMPTY`). Position = behind the back row by `1.25 * roomDepth` and elevated `0.6 * roomHeight`, looking toward `-Z` screen. | **MVP (Sprint 2.3 / 2.5)** |
| **2. Seat-Selection Mode** | Overhead-angled interactive orbit view optimized for picking individual seats across stepped rows without backrest occlusion. | Smoothly lerps `CameraControls` to a steeper top-down pitch (`~45°–55°` above horizontal) centered on the clicked or hovered section. | **MVP (Sprint 2.5)** |
| **3. First-Person Screen Preview Mode (Optional)** | Virtual "eye-level view from your seat" looking directly at the cinema screen (`-Z`) from the selected seat's anchor position. | Places camera at `anchor.position + [0, 0.85m (seated eye height), 0]` and sets lookAt target to `[0, screenCenterY, 0]` (`SCREEN_BOTTOM_CENTER` + half screen height). Disables pan, allows look-around rotation. | **Phase 2 Enhancement (Defer to post-MVP or Sprint 2.5 stretch goal)** |

---

## 10. 2D Fallback Architecture (`SeatMap2DView`)

The 2D seatmap is a first-class architectural component rendered from `viewerData.rows[]` (`SeatRowDto[]`) cross-referenced with `viewerData.seats[]` (`ViewerSeatDto[]`) and `viewerData.sweet_box_pairs[]`.

### 10.1 Data Binding & Field Mapping Between `rows[]` and `seats[]`
As verified in the backend code inspection (`src/app/schemas/seatmap_snapshots.py` vs `src/app/schemas/viewer.py`), `viewerData.rows[]` uses `SeatPositionSchema`:
- If `pos.is_placeholder === true`: render `<PlaceholderCell2D />` (empty aisle spacing preserving exact column alignment).
- If `pos.is_placeholder === false`: look up the corresponding `ViewerSeatDto` via `seatsBySourceOrder.get(pos.source_order)` to obtain `mapping_status`, `anchor_key`, and canonical `seat_identity`.
- Render `<SeatCell2D />` displaying:
  - Seat label: `${row_label}${seat.seat_number}` (e.g., `A1`, `B2`).
  - Category styling: Standard, VIP, or Sweet Box (with a visual bridge connecting adjacent Sweet Box cells sharing the same `couple_code`).
  - Status & selectability: Available, Sold, Selected, or Unpriced.
  - 3D Mapping indicator: When `viewerData.model.model_available === true` and `seat.mapping_status !== "MAPPED"`, show a subtle `"2D"` indicator dot so users understand why that seat is only visible in the 2D view.

### 10.2 Fallback Reason Banner Matrix
When `fallback.render_mode === "2D_FALLBACK"` (or when a client runtime WebGL/GLB error triggers fallback), `FallbackNoticeBanner` displays a clear, non-alarming user explanation while keeping the 2D seatmap 100% functional:

| `fallback_reason` / Client Trigger | User-Facing Banner Message | Diagnostic Badge (Non-Sensitive) |
| :--- | :--- | :--- |
| `ROOM_UNRESOLVED` / `ROOM_AMBIGUOUS` / `ROOM_CONFLICT` | *"3D room preview is not yet linked for this auditorium. You can view prices and select seats using the 2D seatmap below."* | `room_context.resolution_status` |
| `MODEL_NOT_PUBLISHED` / `MODEL_NOT_FOUND` / `MODEL_NOT_VALIDATED` / `PUBLICATION_NOT_EFFECTIVE` | *"A 3D model is not published for this historical showtime snapshot. Displaying the official 2D seat layout."* | `fallback.fallback_reason` |
| `ASSET_UNAVAILABLE` | *"The 3D room asset is temporarily unavailable. Displaying the 2D seat layout."* | `ASSET_UNAVAILABLE` |
| `CLIENT_WEBGL_OR_GLB_ERROR` | *"3D rendering could not be initialized on this device. Switched to 2D seatmap."* | Client Runtime Fallback |

---

## 11. Performance, Scalability, Security & Reliability

### 11.1 Performance & Scalability Strategy
1. **Instanced Seat Rendering (`THREE.InstancedMesh` / Drei `<Instances>`):**
   - A large IMAX or Starium auditorium can contain 300–500 seats. Rendering 500 separate `<mesh>` and `<material>` nodes causes 500+ draw calls per frame.
   - `SeatLayer` groups mapped seats by geometry archetype (`STANDARD`, `VIP`, `SWEET_BOX`) into `THREE.InstancedMesh` buffers (3 draw calls total for all seats in the auditorium).
   - Per-instance transform matrices are composed once from `toThreeTransform(seat.position, seat.rotation)` when `viewerData` loads.
   - Per-instance colors (`instanceColor`) are updated in $O(1)$ when `hoveredSeatKey` or `selectedSeatKeys` changes, followed by `invalidate()` to trigger a single on-demand frame render.
2. **On-Demand Frame Loop (`frameloop="demand"`):**
   - The R3F `<Canvas>` only renders a frame when camera controls move, a seat is hovered/selected, or the window resizes—reducing idle GPU/battery usage on laptops and mobile devices to near 0%.
3. **Content-Addressable In-Memory GLB Cache:**
   - Keyed by `${model_version_id}:${asset_sha256}` with a configurable LRU cap (e.g., max 3 room models in RAM, ~60–100 MB budget). Switching between showtimes in the same physical room reuses the parsed geometry instantaneously.

### 11.2 Security & Reliability Architecture
1. **Capability Token Lifecycle & Zero-Leak Policy:**
   - The frontend treats `model.asset_url` as an opaque, short-lived capability URL (`asset_token_expires_at`).
   - Before any URL or error is logged to `console` or telemetry, `redactUrl(url)` replaces `([?&]token=)[^&\s]+` with `$1[REDACTED]`—matching the backend's `SensitiveTokenFilter`.
   - The frontend never stores capability tokens in `localStorage`, `sessionStorage`, cookies, or browser URL query parameters.
2. **Proactive & Reactive Token Refresh:**
   - Before initiating a GLB download, `useRoomGlbAsset` checks if `Date.now() >= Date.parse(model.asset_token_expires_at) - 30_000` (within 30 seconds of expiry). If expired or near expiry, it refetches `GET /api/v1/seatmap-snapshots/${snapshotId}/viewer` (`cache: "no-store"`) to obtain a freshly minted token for the same historical snapshot.
   - If the asset endpoint returns `HTTP 401` (`CAPABILITY_TOKEN_EXPIRED`), the loader performs at most 1 automatic descriptor refetch + retry before falling back to 2D.
3. **Strict Origin & Path Validation:**
   - `glbAssetLoader` verifies that `model.asset_url` starts with `/api/v1/assets/room-model-versions/` (or the configured `VITE_API_BASE_URL` + `/api/v1/assets/room-model-versions/`). Arbitrary external URLs are rejected on the client to prevent SSRF/XSS vector injection.
4. **No Admin Secrets in Frontend Bundle:**
   - `ADMIN_API_KEY`, `ASSET_CAPABILITY_SECRET`, and CGV credentials never appear in any `VITE_*` environment variable or frontend code.

---

## 12. Required Architecture Diagrams

### 12.1 Frontend Application Architecture
```mermaid
flowchart TB
    subgraph Browser["Browser Client (React + TypeScript + Vite)"]
        Router["React Router (/browse, /snapshots/:snapshotId/viewer)"]
        
        subgraph FeatureModules["Feature Modules"]
            CatalogMod["Catalog & Showtime Module"]
            ViewerMod["3D & 2D Viewer Module"]
            BookingMod["Booking Request Summary Module"]
        end

        subgraph StateLayer["State & Domain Layer"]
            RQ["TanStack Query (Server State Cache, no-store on Viewer)"]
            Zustand["Zustand Viewer Store (Transient UI, Selection, Camera, ViewMode)"]
            Domain["Pure Domain Logic (Selection Rules, SweetBox Pairing, Coordinate Math)"]
            GlbCache["Hash-Keyed In-Memory GLB Cache (version_id + asset_sha256)"]
        end

        subgraph RenderEngines["Viewport Renderers"]
            R3F["React Three Fiber 3D Canvas (RoomModel + Instanced SeatLayer)"]
            Grid2D["2D Seatmap Fallback & Companion Grid (rows[])"]
        end

        ApiClient["HTTP API Client (AbortController, Redaction, ErrorResponse Parser)"]
    end

    subgraph FastAPI["FastAPI Backend (/api/v1)"]
        CatalogAPI["GET /cinemas, /movies, /showtimes/*"]
        SnapshotAPI["POST & GET /seatmap-snapshots/*"]
        ViewerAPI["GET /seatmap-snapshots/{id}/viewer (Cache-Control: no-store)"]
        AssetAPI["GET /assets/room-model-versions/{id}?token=HMAC"]
    end

    Router --> CatalogMod
    Router --> ViewerMod
    ViewerMod --> BookingMod
    CatalogMod --> RQ
    ViewerMod --> RQ
    ViewerMod --> Zustand
    Zustand --> Domain
    ViewerMod --> R3F
    ViewerMod --> Grid2D
    R3F --> GlbCache
    RQ --> ApiClient
    GlbCache --> ApiClient
    ApiClient --> CatalogAPI
    ApiClient --> SnapshotAPI
    ApiClient --> ViewerAPI
    ApiClient --> AssetAPI
```

### 12.2 Viewer Component Hierarchy
```mermaid
flowchart TD
    VP["ViewerPage (/snapshots/:snapshotId/viewer)"]
    VP --> VLS["ViewerLoadingState"]
    VP --> VES["ViewerErrorState (404 / 422 / 500)"]
    VP --> CRV["CinemaRoomViewer"]

    CRV --> VH["ViewerHeader (Cinema, Room Display Name, Captured Timestamp, Refresh Snapshot)"]
    CRV --> BDB["BookingDisclaimerBanner ('Request Only — Seats Not Held')"]
    CRV --> VMS["ViewerModeSwitcher (3D / 2D Toggle + Camera Preset Controls)"]
    CRV --> PMB["PartialMappingBanner (Shown when render_mode == 3D_PARTIAL)"]
    CRV --> FNB["FallbackNoticeBanner (Shown when render_mode == 2D_FALLBACK or WebGL Error)"]

    CRV --> Viewport["Main Interactive Viewport"]
    Viewport --> VC["ViewerCanvas (R3F Canvas + WebGLContextGuard + ErrorBoundary)"]
    Viewport --> S2D["SeatMap2DView (2D Auditorium Grid from rows[])"]

    VC --> RL["RoomLighting"]
    VC --> VCam["ViewerCamera (Overview / SeatFocus / ScreenPreview)"]
    VC --> VCtrl["ViewerControls (Orbit / CameraControls)"]
    VC --> RSR["RoomSceneRoot (MODEL_LOCAL Origin [0,0,0], Scale [1,1,1])"]

    RSR --> RM["RoomModel (Static GLB Scene Primitive)"]
    RSR --> SL["SeatLayer (Dynamic Mapped Seats)"]
    SL --> SIG["SeatInstanceGroup (InstancedMesh per SeatType: STANDARD, VIP, SWEET_BOX)"]
    SL --> SBCC["SweetBoxCoupleConnectors"]

    S2D --> SR2D["SeatRow2D (row_label, positions[])"]
    SR2D --> SC2D["SeatCell2D (Real Seat + Price + Unmapped Badge)"]
    SR2D --> PC2D["PlaceholderCell2D (Aisle / Layout Gap)"]

    CRV --> ST["SeatTooltip (Hover Price Breakdown & Couple Info)"]
    CRV --> SLeg["SeatLegend (Color & Category Key)"]
    CRV --> SSD["SelectionSummaryDrawer (Selected Seats, SweetBox Pairs, Total VND, Request CTA)"]
```

### 12.3 Snapshot-to-Viewer End-to-End Data Flow
```mermaid
sequenceDiagram
    autonumber
    actor User as Customer
    participant UI as Catalog & Viewer UI
    participant API as Frontend API Client
    participant BE as FastAPI Backend (/api/v1)
    participant GLB as Asset Delivery Endpoint

    User->>UI: Select Cinema & Show Date
    UI->>API: getCinemas() & getShowtimesByCinema(cinemaId, date)
    API->>BE: GET /api/v1/showtimes/by-cinema/{cinemaId}?date=YYYY-MM-DD
    BE-->>UI: ShowtimeListApiResponse (sessions + room_name)

    User->>UI: Click Showtime Session
    UI->>API: createSeatmapSnapshot({ cinema_id, session_id, show_date, cgv_room_label })
    API->>BE: POST /api/v1/seatmap-snapshots
    BE-->>UI: 201 Created (source_snapshot_id)

    UI->>UI: Navigate to /snapshots/{source_snapshot_id}/viewer
    UI->>API: getViewerDescriptor(source_snapshot_id)
    API->>BE: GET /api/v1/seatmap-snapshots/{snapshot_id}/viewer (no-store)
    BE-->>UI: 200 OK ViewerApiResponse (schema_version=1, model, seats, sweet_box_pairs, rows)

    alt model.model_available == true
        UI->>API: loadRoomGlb(model.asset_url, model_version_id, asset_sha256)
        alt Cache Miss in GlbAssetCache
            API->>GLB: GET /api/v1/assets/room-model-versions/{version_id}?token=HMAC
            alt HTTP 401 CAPABILITY_TOKEN_EXPIRED
                API->>BE: Refetch GET /api/v1/seatmap-snapshots/{snapshot_id}/viewer
                BE-->>API: Fresh capability token in model.asset_url
                API->>GLB: Retry GET /api/v1/assets/room-model-versions/{version_id}?token=NEW_HMAC
            end
            GLB-->>API: 200 OK model/gltf-binary stream
            API-->>UI: Parsed GLTF Scene cached by (version_id, sha256)
        end
        UI->>UI: Render 3D RoomModel + Instanced SeatLayer in MODEL_LOCAL space
    else model.model_available == false
        UI->>UI: Render SeatMap2DView with FallbackNoticeBanner
    end
```

### 12.4 3D Rendering & Seat-Mapping Lifecycle
```mermaid
stateDiagram-v2
    [*] --> FetchingDescriptor: Mount ViewerPage(snapshotId)
    FetchingDescriptor --> DescriptorError: HTTP 404 / 422 / 500
    FetchingDescriptor --> EvaluatingRenderMode: HTTP 200 (schema_version == 1)

    state EvaluatingRenderMode {
        [*] --> CheckModelAvailable
        CheckModelAvailable --> Fallback2DReady: model_available == false
        CheckModelAvailable --> CheckWebGLSupport: model_available == true
        CheckWebGLSupport --> Fallback2DReady: WebGL Unsupported
        CheckWebGLSupport --> LoadingGlbAsset: WebGL Supported
    }

    LoadingGlbAsset --> RefreshingExpiredToken: HTTP 401 Token Expired (once)
    RefreshingExpiredToken --> LoadingGlbAsset: Fresh asset_url obtained
    RefreshingExpiredToken --> Fallback2DReady: Refresh Failed
    LoadingGlbAsset --> Fallback2DReady: HTTP 403 / 404 / 409 / Parse Error

    LoadingGlbAsset --> BindingSeatAnchors: GLB Scene Ready

    state BindingSeatAnchors {
        [*] --> PartitionSeats
        PartitionSeats --> ValidateTransforms: Filter mapping_status == MAPPED
        ValidateTransforms --> ComposeInstancedMatrices: Finite Vec3 + Normalized Quaternion XYZW
        ComposeInstancedMatrices --> MountSceneGraph: Attach RoomModel + SeatLayer to RoomSceneRoot[0,0,0]
    }

    MountSceneGraph --> Interactive3DComplete: render_mode == 3D
    MountSceneGraph --> Interactive3DPartial: render_mode == 3D_PARTIAL (Show 2D Switcher Banner)
    Fallback2DReady --> Interactive2DFallback: Render SeatMap2DView from rows[]

    Interactive3DComplete --> Interactive2DFallback: User clicks '2D View' or WebGL Context Lost
    Interactive3DPartial --> Interactive2DFallback: User clicks '2D View' to pick unmapped seats
    Interactive2DFallback --> Interactive3DComplete: User clicks '3D View' (if model & WebGL healthy)
    Interactive2DFallback --> Interactive3DPartial: User clicks '3D View' (if model & WebGL healthy)
```

### 12.5 3D Fallback Decision Flow
```mermaid
flowchart TD
    Start(["Receive ViewerDataDto (HTTP 200)"]) --> CheckSchema{"schema_version === 1?"}
    CheckSchema -- No --> ErrState["Render ViewerErrorState (Unsupported Schema)"]
    CheckSchema -- Yes --> CheckModel{"model.model_available === true\n&& model.asset_url !== null?"}

    CheckModel -- No --> Mode2DBackend["Active View = 2D_VIEW\nDisplay FallbackNoticeBanner(fallback.fallback_reason)"]
    CheckModel -- Yes --> CheckWebGL{"Browser WebGL2 / WebGL1\nContext Available?"}

    CheckWebGL -- No --> Mode2DWebGL["Active View = 2D_VIEW\nDisplay FallbackNoticeBanner(WEBGL_UNSUPPORTED)"]
    CheckWebGL -- Yes --> LoadGLB["Fetch & Parse GLB via model.asset_url\n(with 1x 401 Token Refresh Retry)"]

    LoadGLB --> CheckGLBOk{"GLB Loaded & Parsed\nSuccessfully?"}
    CheckGLBOk -- No --> Mode2DGlbErr["Active View = 2D_VIEW\nDisplay FallbackNoticeBanner(GLB_LOAD_FAILED)"]

    CheckGLBOk -- Yes --> CheckCompleteness{"fallback.render_mode"}
    CheckCompleteness -- "3D (COMPLETE)" --> Render3DFull["Active View = 3D_VIEW\nAll real seats selectable in 3D + 2D Toggle Available"]
    CheckCompleteness -- "3D_PARTIAL (PARTIAL / EMPTY)" --> Render3DPartial["Active View = 3D_VIEW\nShow PartialMappingBanner + Prominent 2D Switcher for Unmapped Seats"]
```

---

## 13. Implementation Roadmap (Sprints 2.2 – 2.6)

### Sprint 2.2 — Frontend Foundation & Typed API Layer
- **Scope:**
  - Initialize `cgv-mcp/frontend/` with Vite 6, React, TypeScript (strict mode), React Router, TanStack Query, and Zustand.
  - Implement environment configuration (`src/app/config.ts`), HTTP client (`src/api/httpClient.ts`) with `X-Request-ID` extraction, `redactUrl` token scrubber, and standardized `ErrorResponse` handling.
  - Author all TypeScript DTO interfaces (`common.dto.ts`, `catalog.dto.ts`, `snapshot.dto.ts`, `viewer.dto.ts`) matching the audited backend schemas.
  - Implement pure domain modules (`seatIdentity.ts`, `selectionRules.ts`, `coordinateSystem.ts`, `currency.ts`).
  - Build application shell, routing (`/browse`, `/snapshots/:snapshotId/viewer`), and catalog/showtime selection flow leading to `POST /api/v1/seatmap-snapshots`.
- **Deliverables:** Bootable Vite frontend, typed API client, domain unit tests, and working cinema/movie/showtime browser creating real backend snapshots.
- **Dependencies:** Completed Sprint 1B.4 backend (already accepted).
- **Acceptance Criteria:**
  - `npm run typecheck` and `npm run build` succeed with zero errors.
  - No hardcoded/mock catalog JSON in application runtime code; connects to FastAPI `/api/v1/*`.
  - Pure domain rules enforce atomic Sweet Box pairing and exact integer VND price summation.
- **Tests:** Vitest unit tests for `httpClient`, `redactUrl`, `selectionRules`, `coordinateSystem`, and `currency`.

### Sprint 2.3 — GLB Model Loading, Caching & 3D Scene Foundation
- **Scope:**
  - Install Three.js, `@react-three/fiber`, and `@react-three/drei`.
  - Implement `glbAssetLoader.ts` with `(model_version_id, asset_sha256)` in-memory cache, download progress tracking, strict path prefix validation, explicit geometry/material/texture disposal, and `401 CAPABILITY_TOKEN_EXPIRED` retry hook.
  - Implement `ViewerCanvas`, `WebGLContextGuard`, `RoomSceneRoot` (`[0,0,0]` unscaled coordinate root), `RoomModel`, `RoomLighting`, `ViewerCamera` (Overview Mode framing), and `ViewerControls`.
- **Deliverables:** Working 3D auditorium canvas capable of loading capability-protected `.glb` room assets with zero coordinate distortion and clean WebGL fallback.
- **Dependencies:** Sprint 2.2.
- **Acceptance Criteria:**
  - GLB models load via capability URL and render in `MODEL_LOCAL` space (`+Y` up, `-Z` forward, meters) without auto-centering or scaling offsets.
  - Navigating away or evicting cache disposes Three.js resources cleanly without memory leaks.
  - Simulated WebGL context loss or corrupt GLB binary transitions smoothly to fallback state without crashing the React tree.
- **Tests:** Unit tests for `glbAssetLoader` (cache hit by SHA-256, 401 token refresh callback, URL prefix guard, resource disposal) + component tests for `WebGLContextGuard`.

### Sprint 2.4 — Viewer API Integration & 2D Fallback Seatmap
- **Scope:**
  - Implement `useViewerDescriptor(snapshotId)` hook enforcing `cache: "no-store"` and `schema_version === 1` validation.
  - Implement `useViewerStore` binding server descriptor data into `NormalizedViewerLookup` (`seatsByKey`, `seatsBySourceOrder`, `sweetBoxPairsByCode`).
  - Build `ViewerHeader`, `BookingDisclaimerBanner`, `ViewerModeSwitcher`, `PartialMappingBanner`, and `FallbackNoticeBanner` covering all 10 `ViewerFallbackReason` values.
  - Build the complete `SeatMap2DView` (`SeatRow2D`, `SeatCell2D`, `PlaceholderCell2D`) using `viewerData.rows[]` cross-referenced by `source_order`.
  - Build `SelectionSummaryDrawer` and `BookingRequestModal` showing selected seats, Sweet Box pairs, integer VND breakdown, and explicit booking-assistance disclaimers.
- **Deliverables:** Full end-to-end 2D viewer and fallback workflow integrated with live backend `GET /api/v1/seatmap-snapshots/{snapshot_id}/viewer`.
- **Dependencies:** Sprint 2.2, Sprint 2.3.
- **Acceptance Criteria:**
  - All 10 backend `ViewerFallbackReason` states render accurate, user-friendly explanations and a functional 2D seatmap.
  - Layout placeholders (`is_placeholder: true`) render as non-interactive gaps; unmapped real seats remain selectable in 2D if `is_selectable: true`.
  - Refreshing a snapshot creates a new snapshot explicitly (`POST /api/v1/seatmap-snapshots`) and navigates to the new `snapshot_id` rather than mutating historical state in place.
- **Tests:** Component & integration tests for `ViewerPage`, `SeatMap2DView`, `SelectionSummaryDrawer`, and all fallback reason banners.

### Sprint 2.5 — 3D Seat Visualization, Instancing & Camera Interaction
- **Scope:**
  - Implement `SeatLayer`, `SeatInstanceGroup` (`THREE.InstancedMesh` partitioned by `STANDARD`, `VIP`, `SWEET_BOX`), and `SweetBoxCoupleConnectors` inside `RoomSceneRoot`.
  - Apply validated anchor transforms (`Vec3Dto` + `QuaternionDto` XYZW) and dynamic per-instance state coloring (`AVAILABLE`, `SOLD`, `UNKNOWN`, `HOVERED`, `SELECTED`).
  - Implement 3D pointer hover (`SeatTooltip`) and click selection synchronized bidirectionally with `SeatMap2DView` via `useViewerStore`.
  - Implement camera transition between **Overview Mode** and **Seat-Selection Mode** (plus optional **Screen Preview Mode** from a selected seat's anchor position).
- **Deliverables:** Complete interactive 3D + 2D hybrid digital twin viewer.
- **Dependencies:** Sprint 2.3, Sprint 2.4.
- **Acceptance Criteria:**
  - Mapped seats appear at their exact authored 3D anchor positions and orientations inside the room model.
  - Clicking or hovering a seat in 3D updates the 2D view and `SelectionSummaryDrawer` instantaneously, and vice versa.
  - Clicking either half of a Sweet Box pair in 3D or 2D selects/deselects both paired seats atomically and adds `selling_pair_price` once.
  - Unmapped seats (`mapping_status !== "MAPPED"`) are never rendered at `(0,0,0)` in 3D and are clearly accessible via the 2D switcher.
- **Tests:** Unit and component tests for `SeatLayer` matrix composition, instanced color updates, Sweet Box atomic 3D/2D synchronization, and camera mode transitions.

### Sprint 2.6 — End-to-End Viewer Integration & Resilience Verification
- **Scope:**
  - Comprehensive end-to-end integration test suite verifying the full frontend against the FastAPI + PostgreSQL backend test harness.
  - Verify historical snapshot immutability (old snapshot stays bound to historical model version v1 after v2 is published).
  - Verify expired capability token recovery (`401` -> descriptor refetch -> GLB load success).
  - Verify large auditorium performance (300+ seats via instanced rendering) and accessibility/keyboard navigation in `SeatMap2DView`.
- **Deliverables:** End-to-end test suite and Sprint 2 verification report.
- **Dependencies:** Sprints 2.2–2.5.
- **Acceptance Criteria:**
  - All unit, component, and E2E integration tests pass with zero regressions in backend or frontend suites.
  - Zero capability token leaks in console logs or error boundaries.
- **Tests:** Automated E2E and integration test suite covering complete 3D, partial 3D, 2D fallback, Sweet Box pricing, token refresh, and WebGL failure recovery.

---

## 14. Risks, Mitigations & Open Questions

### 14.1 Architectural Risks & Mitigations

| Risk ID | Description | Likelihood | Impact | Mitigation Strategy |
| :--- | :--- | :---: | :---: | :--- |
| **R-1** | **`rows[]` vs `seats[]` Field Name Divergence:** `SeatPositionSchema` in `rows[]` uses `is_placeholder`, `seat_id`, `source_seat_id`, `seat_status`, whereas `ViewerSeatSchema` in `seats[]` uses `seat_identity`, `cgv_seat_id`, `availability_status`, `mapping_status`. | Certain (Verified in Code) | High | Documented explicitly in Section 5.3. `NormalizedViewerLookup` indexes `seats[]` by `source_order` (`seatsBySourceOrder`) so `SeatMap2DView` joins every non-placeholder `SeatPositionDto` with its `ViewerSeatDto` in $O(1)$ time. |
| **R-2** | **Capability Token Rotation Defeating Naive `useGLTF` Caching:** Every call to `/viewer` mints a fresh HMAC token timestamp, changing the `asset_url` query string and causing standard URL-keyed loaders to re-download the GLB. | Certain | Medium | Custom `glbAssetLoader` caches parsed GLTF assets by `${model_version_id}:${asset_sha256}` while using `model.asset_url` only for the network fetch on cache miss. |
| **R-3** | **3D Coordinate Desynchronization from Auto-Centering:** Developers using Drei `<Center>` or `<Stage>` around `<RoomModel>` would shift the room mesh away from authored seat anchor coordinates. | Medium | Critical | Strictly forbidden by architecture contract (Section 7.3). Enforced via `<RoomSceneRoot>` unit test verifying identity transform `[0,0,0]` on both `RoomModel` and `SeatLayer`. |
| **R-4** | **Upstream CGV Latency / Outage During `POST /api/v1/seatmap-snapshots`:** Live snapshot creation depends on upstream CGV API responsiveness. | Medium | Medium | 15s timeout with explicit fallback action in UI to load `GET /api/v1/seatmap-snapshots/latest` for the showtime if a recent snapshot exists in PostgreSQL. |
| **R-5** | **Customer Misunderstanding Booking Request as Confirmed Hold:** Users accustomed to commercial ticketing sites might assume selecting a seat locks it on CGV. | Medium | High | Persistent `BookingDisclaimerBanner`, explicit *"Request Only — Not Held"* badges on selected seats, and mandatory acknowledgment checkbox in `BookingRequestModal`. |

### 14.2 Resolved vs. Open Questions for Sprint 2.2
- **Are there any backend blockers preventing Sprint 2.2 from starting?**
  - **No.** All required catalog, showtime, snapshot, viewer descriptor (`v1.1`), and capability-gated asset delivery endpoints are implemented, hardened, and verified with `CORS_ORIGINS` already configured for `http://localhost:5173`.
- **How should booking request submission be handled before a dedicated backend booking-request persistence table is introduced?**
  - In Sprint 2.2–2.6, the `SelectionSummaryDrawer` / `BookingRequestModal` compiles a structured, copyable/exportable booking request summary containing `snapshot_id`, `cinema_id`, `session_id`, `show_date`, `room_display_name`, selected `seat_identity` / `area_code` list, `row_label` + `seat_number` labels, `couple_code`s, and the exact integer VND price breakdown for the administrator. When a dedicated booking-request submission endpoint is added in a future backend sprint, `BookingRequestModal` will wire directly to it.
