# SPRINT 2.4 — 2D/3D SEAT INTERACTION INTEGRATION REPORT

**Project:** CGV 3D Booking Assistance Platform  
**Sprint:** 2.4 — 2D/3D Seat Interaction Integration  
**Date:** 2026-11-23  
**Status:** COMPLETE & VERIFIED  
**Repository:** `cgv-mcp/`  
**Frontend Directory:** `cgv-mcp/frontend/`

---

## 1. Architecture Changes

Sprint 2.4 bridges the gap between raw backend API data (`GET /api/v1/seatmap-snapshots/{snapshot_id}/viewer`) and the customer-facing frontend viewing experience. Prior to this sprint, the 3D canvas rendered procedural graybox test geometry with synthetic IDs (`GBX-R01-S01` .. `GBX-R18-S24`), completely separated from real CGV seat identities and live inventory.

### Key Architectural Evolution:
```
                                +-----------------------------------+
                                |    Backend Viewer Read API        |
                                |  GET /.../snapshots/{id}/viewer   |
                                +-----------------+-----------------+
                                                  | ViewerDataDto
                                                  v
                                +-----------------------------------+
                                |     realSeatAdapter.ts            |
                                |  • Identity normalization         |
                                |  • Transform validation           |
                                |  • Sweet Box atomic grouping      |
                                |  • RealSeatmapViewModel           |
                                +-----------------+-----------------+
                                                  |
                                                  v
                    +-------------------------------------------------------------+
                    |             ViewerStore (State Management)                  |
                    |  • Single Source of Truth: selectedSeatKeys (Set<string>)   |
                    |  • Isolated Synthetic Graybox: selectedSyntheticSeatIds     |
                    |  • Atomic Sweet Box Pair Logic                              |
                    |  • Integer VND Pricing Computation                          |
                    +-----------------------------+-------------------------------+
                                                  |
                         +------------------------+------------------------+
                         |                                                 |
                         v                                                 v
           +---------------------------+                     +---------------------------+
           |     Seatmap2D (DOM)       |                     | RealSeatInstanceBatch     |
           | • Accessible Grid View    | <=================> | • Three.js InstancedMesh  |
           | • Screen Orientation Bar  |   Bidirectional     | • MODEL_LOCAL Transforms  |
           | • Unanchored Seats Select |   Reactive Sync     | • Dynamic Instance Colors |
           | • Keyboard & Touch Nav    |                     | • Pointer Click/Hover     |
           +---------------------------+                     +---------------------------+
                         \                                                 /
                          +-----------------------+-----------------------+
                                                  |
                                                  v
                               +-------------------------------------+
                               | Selection Summary & Booking Request |
                               | • Total Seats / Sweet Box Pairs     |
                               | • Exact Integer VND Selling Price   |
                               +-------------------------------------+
```

- **Domain Layer (`realSeatAdapter.ts`):** Converts raw backend `ViewerDataDto` into a strongly-typed `RealSeatmapViewModel` containing validated transforms, 2D row/placeholder grids, and Sweet Box pair mappings.
- **Unified Selection Domain (`viewerStore.ts`):** Establishes `selectedSeatKeys` (`Set<string>`) as the single source of truth for real CGV seat selections.
- **Bidirectional 2D/3D Synchronization:** Real-time synchronization without state divergence, event bounce, or circular loops. Toggling a seat in 2D updates its visual representation in 3D, and picking a seat in 3D updates the 2D grid and the bottom summary bar.
- **Experience Mode Flexibility:** Customers and operators can seamlessly switch between `Combined (3D + 2D)`, `3D Auditorium View`, and `2D Seatmap` views without losing active selections.

---

## 2. Domain Adapter Design (`realSeatAdapter.ts`)

The domain adapter `buildRealSeatmapViewModel(dto: ViewerDataDto)` isolates UI rendering components from raw DTO structures, enforcing domain invariants:

```typescript
export interface RealSeatViewModel {
  readonly seatIdentity: string;          // Authoritative identity (matching area_code)
  readonly cgvSeatId: string | null;      // Display seat number / row-local identifier
  readonly rowLabel: string;
  readonly seatNumber: string;
  readonly seatType: NormalizedSeatType;  // STANDARD | VIP | SWEET_BOX | UNKNOWN
  readonly availabilityStatus: NormalizedSeatStatus; // AVAILABLE | SOLD | UNKNOWN
  readonly isSelectable: boolean;         // availabilityStatus === AVAILABLE && isPriced
  readonly isPriced: boolean;
  readonly originalPrice: number | null;
  readonly applicableDelta: number | null;
  readonly sellingPrice: number | null;
  readonly currency: string;
  readonly coupleCode: string | null;
  readonly isSweetBox: boolean;
  readonly colorHex: string | null;
  readonly sourceOrder: number;
  readonly isSynthetic: false;            // Explicit compile-time & runtime flag
  readonly hasValid3DAnchor: boolean;     // Valid coordinates and quaternion
  readonly mappingStatus: ViewerSeatMappingStatus;
  readonly anchorKey: string | null;
  readonly position: Vec3Dto | null;      // MODEL_LOCAL meters
  readonly rotation: QuaternionDto | null;
}
```

### Invariants Enforced:
1. **Real vs Synthetic Separation:** All real seats strictly carry `isSynthetic: false`. Synthetic graybox IDs (`GBX-...`) can never be mistaken for real CGV seats.
2. **Transform Validation:** Transforms are validated against `toThreeTransform()`. Positions must be finite real numbers. Quaternions must be finite and normalized ($0.98 \le \lVert q \rVert^2 \le 1.02$). Any seat failing these checks has `hasValid3DAnchor = false`.
3. **Duplicate Identity Invalidation:** A two-pass scan detects duplicate identities across `dto.seats`. Any duplicate identity is flagged with `mappingStatus = "INVALID_IDENTITY"`, `hasValid3DAnchor = false`, and `isSelectable = false`.
4. **2D Row Grid Construction:** Constructs 2D rows preserving backend `source_order` and `column` layout. Placeholders (`is_placeholder: true`) are preserved as spatial visual gaps between seats.

---

## 3. Identity Mapping Strategy

### Seat Identity Hierarchy:
1. **Primary Key:** `seat_identity` (canonical area code string, e.g., `"00100101"`).
2. **Forbidden as Primary Key:** Row-local `cgv_seat_id` (e.g. `"1"`) or column index alone is strictly rejected as a global key because multiple rows share the same seat number.
3. **Sweet Box Key:** `couple_code` (e.g. `"SB-01"`), linking two distinct seat identities.

### 6-Way Seat Classification:
| Category | Identity Source | `hasValid3DAnchor` | Selectable in 2D | Selectable in 3D | Rendered In |
|---|---|:---:|:---:|:---:|---|
| **Real Seat (Anchored)** | Canonical `seat_identity` | `true` | Yes (if available) | Yes (if available) | 2D Seatmap + 3D Mesh |
| **Real Seat (Unanchored)** | Canonical `seat_identity` | `false` | Yes (if available) | No (unmapped) | 2D Seatmap only |
| **Sweet Box Pair** | Canonical `couple_code` | `true` or `false` | Yes (atomic pair) | Yes (if anchored) | 2D Seatmap + 3D Mesh |
| **Unavailable / Sold Seat** | Canonical `seat_identity` | `true` or `false` | No (disabled) | No (unclickable) | 2D Seatmap + 3D Mesh (Muted) |
| **Duplicate / Invalid Seat** | Canonical `seat_identity` | `false` | No (rejected) | No (rejected) | Marked Invalid |
| **Synthetic Graybox Seat** | Procedural `GBX-Rxx-Syy` | N/A (procedural) | No (demo only) | Yes (demo only) | Graybox fallback canvas |

---

## 4. Shared Selection State Design (`viewerStore.ts`)

The viewer store maintains single-source-of-truth state:
- `selectedSeatKeys: Set<string>` — authoritative set of currently selected real `seat_identity` strings.
- `hoveredSeatKey: string | null` — currently hovered real seat identity (synchronized across 2D hover and 3D pointer hover).
- `selectedSyntheticSeatIds: Set<string>` — isolated synthetic graybox set for test fixtures. Real operations never touch this set, and synthetic operations never affect real booking totals.

### Store Actions & Helpers:
- `selectSeat(identity)` / `deselectSeat(identity)` / `toggleSeatByIdentity(identity)`: Atomically handles ordinary seats as well as Sweet Box pairs.
- `selectSweetBoxPair(coupleCode)` / `deselectSweetBoxPair(coupleCode)`: Directly toggles both paired seats.
- `clearSelection()`: Clears all real selections without affecting camera or synthetic states.
- `getSelectionSummary()`: Computes integer VND arithmetic summary.

---

## 5. 2D Seatmap Integration (`Seatmap2D.tsx`)

The 2D seatmap component provides a cinema auditorium representation:
1. **Screen Orientation:** Prominent top banner with curved screen border labeled `"MÀN HÌNH / SCREEN"` giving clear visual orientation.
2. **Auditorium Rows:** Grouped by `rowLabel` (A, B, C...) with row badges on both sides of the row.
3. **Seat Positioning & Gaps:** Accurate seat spacing with placeholders (`is_placeholder: true`) rendered as invisible gaps (`seatmap-placeholder-gap`) to match real cinema aisle and walkway architecture.
4. **Visual Types:** Distinct visual styling for Standard, VIP, and Sweet Box (coupled pill) seats.
5. **3D Anchor Indicator:** Seats mapped in 3D feature a subtle indicator dot (`seat-3d-dot`), while unanchored seats show `[2D Only]` tooltip indicators.
6. **Accessibility & Keyboard Navigation:** Each seat is an accessible `<button>` with ARIA attributes (`role="button"`, `aria-label="A1, STANDARD, AVAILABLE, 89.000 ₫"`, `aria-pressed="true|false"`). Supports `Enter` and `Space` key activation.
7. **Selection Summary Footer:** Displays live count of selected seats, Sweet Box pairs, original CGV price, and total selling price in formatted Vietnamese Đồng (₫).

---

## 6. 3D Viewer Integration (`RealSeatInstanceBatch.tsx`)

The 3D viewer engine renders real anchored seats via hardware-accelerated instancing:
1. **Hardware Instancing:** Uses two Three.js `InstancedMesh` instances (one for seat cushions/backrests, one for armrests) to render all anchored seats in **2 draw calls**, maintaining 60 FPS performance.
2. **Model-Local Transforms:** Position and orientation are computed from `MODEL_LOCAL` coordinates using `toThreeTransform(seat.position, seat.rotation)`.
3. **Dynamic State Coloring:** Instance colors are dynamically updated via `bodyMesh.setColorAt(i, color)`:
   - Selected: Emerald Green (`#10b981`)
   - Hovered: Cyan Blue (`#38bdf8`)
   - VIP: Amber Gold (`#f59e0b`)
   - Sweet Box: Hot Pink (`#ec4899`)
   - Standard Available: Cinema Slate Blue (`#3b82f6`)
   - Sold / Unavailable: Dark Slate Muted (`#475569`)
4. **Pointer Interaction & Drag Rejection:** Tracks pointer down and up positions. If pointer movement exceeds 5 pixels (indicating camera orbit, pan, or zoom), the click event is discarded, preventing accidental seat toggles while maneuvering the 3D camera.
5. **Demand Rendering:** R3F operates in `frameloop="demand"` mode; color and hover updates invoke `invalidate()` to trigger re-renders only when state changes.

---

## 7. Sweet Box Behavior

Sweet Box seats represent coupled pairs with strict business rules:
1. **Atomic Selection:** Clicking either seat in the pair selects both seats simultaneously.
2. **Atomic Deselection:** Clicking either seat in an already selected pair deselects both seats simultaneously.
3. **Unavailability Propagation:** If either seat in the pair is `SOLD`, neither seat can be selected. The entire pair is treated as unavailable.
4. **Visual Cohesion:** In 2D, Sweet Box seats are visually styled with distinct couple styling and connected pill borders. In 3D, Sweet Box seats are highlighted in distinct magenta/pink (`#ec4899`).

---

## 8. Pricing Behavior

Pricing calculations enforce strict integer VND arithmetic to prevent floating-point inaccuracies:
1. **Single Pair Price:** Sweet Box pair pricing is applied **once per couple**, never multiplied by 2.
   - Example from backend snapshot: Pair `SB-01` has `original_pair_price = 240,000 ₫`, `selling_pair_price = 280,000 ₫`. Selecting both seats adds exactly 280,000 ₫ to the total selling price.
2. **Delta Pricing Model:**
   $$\text{Total Selling Price} = \sum \text{Ordinary Selling Prices} + \sum \text{Sweet Box Selling Pair Prices}$$
3. **Integer Arithmetic:** All arithmetic operations are performed using pure integer addition.
4. **Currency Formatting:** Display prices use Vietnamese locale currency formatting (e.g. `280.000 ₫`).

---

## 9. Fallback & Experience Modes

When 3D assets or room mappings are incomplete or unavailable:
1. **Graceful Fallback:** If `viewerData.fallback.fallback_reason !== "NONE"`, an alert banner (`viewer-fallback-banner`) is rendered above the viewer explaining the fallback reason (e.g. `ROOM_NOT_MAPPED`, `SEAT_MAPPING_INCOMPLETE`).
2. **Unanchored Seat Eligibility:** Unanchored real seats remain 100% selectable in the 2D seatmap. The platform never blocks customer bookings due to missing 3D models or incomplete 3D mapping coordinates.
3. **Experience Mode Switcher:**
   - **Combined (3D + 2D):** Splits screen between the interactive 3D auditorium and the 2D seatmap.
   - **3D Auditorium View:** Expands the 3D canvas for immersive seat inspection.
   - **2D Seatmap:** Shows the 2D grid for fast, high-density booking on low-power devices.
4. **WebGL Context Safeguard:** In environments without WebGL hardware acceleration, the 3D canvas displays an informative fallback message while the 2D seatmap remains fully operational.

---

## 10. Files Created and Modified

### Created:
1. `frontend/src/features/viewer/domain/realSeatAdapter.ts`: Adapter converting backend `ViewerDataDto` to `RealSeatmapViewModel`.
2. `frontend/src/features/viewer/components/Seatmap2D.tsx`: Interactive 2D cinema seatmap component with accessibility, placeholders, and pricing summary.
3. `frontend/src/features/viewer/seats/RealSeatInstanceBatch.tsx`: Three.js instanced mesh renderer for real anchored seats.
4. `frontend/src/features/viewer/utils/webglSupport.ts`: WebGL detection and caching utility.
5. `frontend/tests/seatInteractionIntegration.test.tsx`: 20 comprehensive unit and integration tests.

### Modified:
1. `frontend/src/features/viewer/store/viewerStore.ts`: Added `realSeatmap` view model, Sweet Box atomic pair helpers, and real selection queries.
2. `frontend/src/features/viewer/seats/SeatRenderer.tsx`: Integrated `RealSeatInstanceBatch` with fallback to graybox fixture when no snapshot is loaded.
3. `frontend/src/features/viewer/seats/seatMaterials.ts`: Added `SEAT_PALETTE_HEX` color constants.
4. `frontend/src/features/viewer/components/ViewerToolbar.tsx`: Updated to display real selected seat counts when active.
5. `frontend/src/features/viewer/components/ViewerStats.tsx`: Added anchored vs total seat metrics.
6. `frontend/src/features/viewer/components/ViewerRoutePlaceholder.tsx`: Added experience mode switcher and fallback warning banner.
7. `frontend/src/features/viewer/components/ViewerCanvas.tsx`: Cleaned up WebGL import structure.
8. `frontend/src/styles/index.css`: Added styles for 2D seatmap, screen orientation curve, status legend, and fallback banners.

---

## 11. Automated Test Results

### Frontend Vitest Suite (`npm test`):
```text
 ✓ tests/dtoCompatibility.test.ts (5 tests)
 ✓ tests/coordinateSystem.test.ts (7 tests)
 ✓ tests/selectionRules.test.ts (8 tests)
 ✓ tests/apiClient.test.ts (7 tests)
 ✓ tests/webglLifecycle.test.tsx (7 tests)
 ✓ tests/viewerStoreAndApp.test.tsx (3 tests)
 ✓ tests/grayboxViewerEngine.test.tsx (13 tests)
 ✓ tests/seatInteractionIntegration.test.tsx (20 tests)

 Test Files  8 passed (8)
      Tests  70 passed (70)
```

### Backend Pytest Suite (`uv run pytest`):
```text
================= 259 passed, 2 skipped, 1 warning in 34.41s ==================
```
- **Zero regressions** introduced across all 261 backend tests.

---

## 12. Typecheck, Lint, and Build Results

### TypeScript Typecheck (`npm run typecheck`):
```text
> cgv-3d-booking-frontend@0.1.0 typecheck
> tsc --noEmit
[Exit Code: 0 - 0 errors]
```

### ESLint Check (`npm run lint`):
```text
> cgv-3d-booking-frontend@0.1.0 lint
> eslint .
[Exit Code: 0 - 0 errors, 0 warnings]
```

### Vite Production Build (`npm run build`):
```text
> cgv-3d-booking-frontend@0.1.0 build
> tsc --noEmit && vite build

vite v6.4.6 building for production...
✓ 657 modules transformed.
dist/index.html                     0.47 kB │ gzip:   0.30 kB
dist/assets/index-DScEOOdq.css      7.30 kB │ gzip:   2.00 kB
dist/assets/index-uFYmiQMo.js   1,052.70 kB │ gzip: 292.62 kB
✓ built in 4.42s
[Exit Code: 0]
```

---

## 13. Manual Browser Verification Instructions

To manually verify the 2D/3D seat interaction in a live browser:

1. **Start the Development Server:**
   ```powershell
   cd cgv-mcp/frontend
   npm run dev
   ```
2. **Open the Application:**
   Navigate to `http://localhost:5173` in Google Chrome or Microsoft Edge.
3. **Verify Experience Mode Switcher:**
   - Look at the top control bar under the header.
   - Click `"Combined (3D + 2D)"` to see both the 3D auditorium canvas and the 2D seatmap side by side.
   - Click `"3D Auditorium View"` to verify the 3D canvas expands full width.
   - Click `"2D Seatmap"` to verify the 2D grid takes full width.
4. **Verify Bidirectional Selection:**
   - In the 2D seatmap, click on Seat `A1`.
   - Verify Seat `A1` turns Emerald Green (`aria-pressed="true"`) in 2D.
   - Verify the 3D model seat updates its instance color to Emerald Green simultaneously.
   - In 3D, click on another available seat (e.g., in Row B).
   - Verify the corresponding seat button in 2D immediately updates to selected state.
5. **Verify Sweet Box Atomic Pairing:**
   - Click either seat of the Sweet Box pair in Row B.
   - Verify both seats turn selected simultaneously.
   - Verify the bottom summary bar increments by 2 seats and 1 Sweet Box pair, adding the pair price (280,000 ₫) exactly once.
   - Click either seat again and verify both seats are deselected.
6. **Verify Camera Orbit vs Click Discrimination:**
   - Click and drag the 3D scene to orbit the camera across multiple seats.
   - Verify that rotating or panning the camera does **not** trigger accidental seat selections.
7. **Verify Unanchored Seat Booking:**
   - Click on an unanchored seat (marked with `[2D Only]`).
   - Verify it selects normally in 2D and updates the pricing summary.

---

## 14. Known Limitations and Deferred Work

1. **Procedural Geometry vs Full GLTF Mesh:** The 3D viewer currently renders seats via high-performance procedural instancing (`InstancedMesh`). Loading photorealistic GLTF/GLB room meshes with physically based materials (PBR) and lightmaps is deferred to Sprint 2.5.
2. **Camera POI Auto-Focus:** Selecting a seat currently highlights it in place. Automatically animating the camera to orbit or fly directly to the selected seat's point-of-view (POV) is deferred to Sprint 2.5.
3. **Customer Booking Submission Form:** Sprint 2.4 completes the seat selection and price tally domain. Form submission for manual operator processing (collecting customer phone number and special requests) belongs to the checkout/booking handoff sprint.
4. **Third-Party Booking Boundary:** As an architectural invariant, this booking assistance platform **never** executes automated booking transactions against CGV (`add_tickets` or `book_order_by_compound`). All actual reservations are manually confirmed by the human operator.
