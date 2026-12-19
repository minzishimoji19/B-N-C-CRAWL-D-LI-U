# SPRINT 2.3 — 3D VIEWER ENGINE & GRAYBOX SCENE IMPLEMENTATION REPORT

**Project:** CGV 3D Booking Assistance Platform  
**Sprint:** 2.3 — 3D Viewer Engine & Graybox Scene  
**Date:** 2026-11-23  
**Status:** COMPLETE & VERIFIED  
**Frontend Root:** `cgv-mcp/frontend/`  
**Backend & Database Modification Status:** ZERO CHANGES (Backend Python code, PostgreSQL schemas, Alembic migrations, and backend tests untouched)  

---

## 1. Executive Summary

Sprint 2.3 delivers the browser-based **3D Cinema Auditorium Viewer Engine** and **Procedural Graybox Scene** on top of the Sprint 2.2 frontend foundation.

Key achievements:
- **Compatible 3D Stack Integration:** Installed `three`, `@types/three`, `@react-three/fiber` (v8 for React 18), and `@react-three/drei` (v9 for React 18 / R3F v8) without upgrading or destabilizing React 18, TypeScript, or Vite.
- **Canonical Coordinate System Compliance:** Enforced identity transform (`position: [0, 0, 0]`, `rotation: [0, 0, 0]`, `scale: [1, 1, 1]`) on `RoomSceneRoot` in right-handed `MODEL_LOCAL` space (`+Y` up, `-Z` forward toward the screen, `METERS`, `UNIT_QUATERNION_XYZW`), validating all 432 seat transforms through Sprint 2.2's `toThreeTransform()`.
- **Procedural Graybox Auditorium (`GrayboxRoom`):** Constructed a recognizable cinema auditorium in meters comprising stepped stadium risers (`AuditoriumFloor`), front screen wall, stage platform, bezel frame, and emissive screen surface at `-Z` (`ScreenAssembly`), left/right acoustic walls, rear projection booth window, upper ceiling canopy, illuminated aisle step markers (`Aisles`), and an unshadowed cinema lighting rig (`LightingRig`).
- **Deterministic 432-Seat Layout (`seatLayoutGenerator.ts`):** Generated 18 stepped rows × 24 seats = **432 synthetic seats** partitioned into `LEFT_BANK`, `CENTER_BANK`, and `RIGHT_BANK` with symmetric aisle walkways and explicit `GBX-Rxx-Sxx` synthetic IDs that are never confused with real CGV `area_code` identities.
- **Instanced Seat Rendering (`SeatInstanceBatch.tsx`):** Rendered all 432 seats using two `THREE.InstancedMesh` batches (1 batch for merged cushion + pedestal + angled backrest with dynamic per-instance state coloring; 1 batch for left/right armrests), maintaining an explicit `instanceId -> syntheticSeatId` lookup table (`SeatInstanceMapping`).
- **Three Camera Modes (`cameraPresets.ts`, `CameraController.tsx`):** Implemented `OVERVIEW`, `SEAT_SELECTION`, and `FIRST_PERSON_PREVIEW` (positioned at seated eye level `+0.78m` above the selected synthetic seat looking toward the `-Z` screen center, with a deterministic fallback to the seating bowl center when no seat is selected).
- **Accessible HTML Toolbar & WebGL Resilience:** Built `ViewerToolbar` and `ViewerStats` outside the `<Canvas>`, integrated `ViewerErrorBoundary` and WebGL context loss / unavailable fallback in `ViewerCanvas`, and preserved all 30 Sprint 2.2 tests while adding 13 new Sprint 2.3 test suites (**43 total passing tests**).

---

## 2. Dependency Versions & Compatibility Note

To maintain 100% compatibility with the existing **React 18 (`18.3.1`)** setup from Sprint 2.2, `@react-three/fiber@^8.17.10` and `@react-three/drei@^9.120.4` were selected (as `@react-three/fiber@9.x` targets React 19). `vite.config.ts` was also configured with `resolve.dedupe: ["three", "react", "react-dom"]`.

| Package | Category | `package.json` Spec | Resolved Lockfile Version |
| :--- | :--- | :--- | :--- |
| `three` | 3D Runtime | `^0.170.0` | `0.170.0` |
| `@types/three` | Dev Dependency | `^0.170.0` | `0.170.0` |
| `@react-three/fiber` | 3D React Reconciler | `^8.17.10` | `8.18.0` |
| `@react-three/drei` | 3D Helpers & Controls | `^9.120.4` | `9.122.0` |
| `react` / `react-dom` | UI Runtime (Unchanged) | `^18.3.1` | `18.3.1` |
| `typescript` | Compiler (Unchanged) | `^5.7.2` | `5.9.3` |
| `vite` | Bundler (Unchanged) | `^6.0.6` | `6.4.6` |
| `vitest` | Test Runner (Unchanged) | `^2.1.8` | `2.1.9` |

---

## 3. Implemented Files & Directory Architecture

```text
cgv-mcp/frontend/src/features/viewer/
├── api/
│   └── viewerApi.ts                     # Sprint 2.2 (preserved)
├── camera/
│   ├── CameraController.tsx             # R3F OrbitControls & PerspectiveCamera pose controller
│   ├── cameraPresets.ts                 # Pure deterministic OVERVIEW, SEAT_SELECTION, FIRST_PERSON_PREVIEW math
│   └── cameraTypes.ts                   # CameraMode, AuditoriumBounds, CameraPose contracts
├── components/
│   ├── ViewerCanvas.tsx                 # Responsive R3F Canvas container + WebGL availability & context-loss guard
│   ├── ViewerErrorBoundary.tsx          # React ErrorBoundary for 3D viewport recovery
│   ├── ViewerLoading.tsx                # Suspense loading indicator
│   ├── ViewerRoutePlaceholder.tsx       # Integrated 3D Graybox Auditorium Viewer + Sprint 2.2 Snapshot Inspector
│   ├── ViewerStats.tsx                  # Diagnostic bar showing seats, batches, draw calls, triangles, root transform
│   └── ViewerToolbar.tsx                # Keyboard-accessible HTML toolbar outside Canvas
├── domain/
│   ├── coordinateSystem.ts              # Sprint 2.2 (preserved & reused for seat transform validation)
│   └── selectionRules.ts                # Sprint 2.2 (preserved & untouched)
├── fixtures/
│   └── grayboxRoomFixture.ts            # Deterministic 432-seat auditorium fixture & physical bounds calculator
├── hooks/
│   ├── useViewerPerformance.ts          # R3F WebGLRenderer draw-call, triangle & geometry probe
│   └── useViewerStore.ts                # Sprint 2.2 (preserved)
├── scene/
│   ├── Aisles.tsx                       # Left & right stepped internal aisles with warm step markers
│   ├── AuditoriumFloor.tsx              # Base slab + 18 stepped stadium seating risers
│   ├── GrayboxRoom.tsx                  # Auditorium shell (floor, walls, rear booth window, canopy, screen, aisles)
│   ├── LightingRig.tsx                  # Low ambient + hemisphere + screen-bounce + house fill lighting
│   ├── RoomSceneRoot.tsx                # Enforces identity transform [0,0,0] / [1,1,1] in MODEL_LOCAL space
│   ├── SceneEnvironment.tsx             # Background color, depth fog & LightingRig
│   └── ScreenAssembly.tsx               # Front -Z wall, raised stage, LED edge strip, bezel & emissive screen
├── seats/
│   ├── SeatInstanceBatch.tsx            # 2-batch THREE.InstancedMesh renderer + pointer hover/click wiring
│   ├── SeatInteractionLayer.tsx         # Pure adapter mapping instanceId -> syntheticSeatId (GBX-Rxx-Sxx)
│   ├── SeatRenderer.tsx                 # Store-connected wrapper inside RoomSceneRoot
│   ├── seatGeometry.ts                  # Merged procedural cushion/pedestal/backrest & armrest BufferGeometries
│   ├── seatLayoutGenerator.ts           # Deterministic 18x24 seat layout generator in model-local meters
│   ├── seatMaterials.ts                 # Reusable MeshStandardMaterials & AVAILABLE/HOVERED/SELECTED hex palette
│   └── seatTypes.ts                     # GrayboxRoomConfig, SyntheticGrayboxSeat, SeatInstanceMapping
├── store/
│   └── viewerStore.ts                   # Extended with isolated graybox, cameraMode & performanceMetrics state
└── types/
    └── viewer.dto.ts                    # Sprint 2.2 (preserved)
```

---

## 4. Coordinate System Verification

The 3D viewer strictly obeys the Sprint 1B.4 / Sprint 2.2 coordinate contract:
- **Handedness & Axes:** Right-handed glTF / Three.js coordinate system with `+Y` up and `-Z` forward.
- **Units & Space:** `METERS` in `MODEL_LOCAL` space.
- **Root Identity Transform (`RoomSceneRoot.tsx`):**
  - `ROOM_SCENE_ROOT_TRANSFORM` is locked to `position: [0, 0, 0]`, `rotation: [0, 0, 0]`, `scale: [1, 1, 1]`, `quaternion: [0, 0, 0, 1]`.
  - No `<Center>`, `<Bounds fit>`, or hidden scene normalization wrapper is used.
- **Unified Quaternion Validation:** Every generated graybox seat transform (`position: { x, y, z }`, `rotation: { x: 0, y: 0, z: 0, w: 1 }`) is validated through Sprint 2.2's `toThreeTransform()` both during layout generation and during `InstancedMesh` matrix composition.

---

## 5. Graybox Room Dimensions & Architectural Layout

Computed deterministically in `computeGrayboxAuditoriumBounds(DEFAULT_GRAYBOX_ROOM_CONFIG)`:

| Auditorium Parameter | Value (Model-Local Meters) | Description |
| :--- | :--- | :--- |
| **Total Width ($X$)** | `22.38 m` (`-11.19 m` to `+11.19 m`) | Spans 24 seat columns, 2 internal aisles (`1.35 m` each), and outer side walkways (`1.20 m` each). |
| **Total Depth ($Z$)** | `26.85 m` (`-15.30 m` to `+11.55 m`) | Front screen surface at `Z = -15.30 m`, Row A at `Z = -8.50 m`, Row R (Row 18) at `Z = +9.35 m`, rear wall at `Z = +11.55 m`. |
| **Ceiling Height ($Y$)** | `9.07 m` (`0.00 m` to `+9.07 m`) | Base floor at `Y = 0.00 m`, Row A riser at `Y = +0.25 m`, Row R riser at `Y = +4.67 m`. |
| **Cinema Screen Surface** | `17.01 m × 6.40 m` at `[0, 4.35, -15.30]` | Centered on the `-Z` front wall above a `0.55 m` high × `2.20 m` deep front stage, facing `+Z` toward the seats. |
| **Seating Bowl Center** | `[0, 2.86, 0.425]` | Reference centroid used by camera presets. |

---

## 6. Synthetic Seat Count & Layout Rules

- **Total Synthetic Seats:** `18 rows × 24 seats/row = 432 seats` (satisfying the 400–450 seat requirement).
- **Row Progression:** Row 0 (`Row A`, `Z = -8.50 m`, `Y = 0.25 m`) to Row 17 (`Row R`, `Z = +9.35 m`, `Y = 4.67 m`) with `rowSpacing = 1.05 m` and `rowElevationStepY = 0.26 m`.
- **Bank & Aisle Partitioning per Row:**
  - `LEFT_BANK`: Seats `0..5` (6 seats, `S01..S06`)
  - Left Internal Stepped Aisle (`1.35 m` shift)
  - `CENTER_BANK`: Seats `6..17` (12 seats, `S07..S18`)
  - Right Internal Stepped Aisle (`1.35 m` shift)
  - `RIGHT_BANK`: Seats `18..23` (6 seats, `S19..S24`)
- **Synthetic Identity Namespace:** Every seat uses `GBX-R{01..18}-S{01..24}` (e.g., `GBX-R01-S01`) and carries `isSyntheticGraybox: true`. Synthetic IDs are never presented as real CGV `area_code` values.

---

## 7. Instanced Rendering Implementation

In `src/features/viewer/seats/SeatInstanceBatch.tsx` and `seatGeometry.ts`:
1. **Merged Reusable Geometries:**
   - `cushionAndBackrestGeometry`: Combines the seat cushion, pedestal support, and reclined backrest (`0.11 rad` backward tilt) into a single indexed `THREE.BufferGeometry`.
   - `armrestsGeometry`: Combines left and right armrests into a second indexed `THREE.BufferGeometry`.
2. **Two `THREE.InstancedMesh` Batches:**
   - Batch 1 renders all 432 seat bodies (`cushionAndBackrestGeometry` + `bodyMaterial`) and receives per-instance colors (`AVAILABLE = #3b82f6`, `HOVERED = #38bdf8`, `SELECTED = #10b981`) via `bodyMesh.setColorAt(i, color)`.
   - Batch 2 renders all 432 armrest frames (`armrestsGeometry` + `armrestMaterial`).
3. **Explicit Instance Mapping (`SeatInstanceMapping`):**
   - `instanceIdToSeatId: readonly string[]` and `seatIdToInstanceId: ReadonlyMap<string, number>` decouple Three.js rendering indices (`0..431`) from synthetic seat IDs (`GBX-R01-S01..GBX-R18-S24`).

---

## 8. Camera System Implementation

Implemented in `src/features/viewer/camera/cameraPresets.ts` and `CameraController.tsx`:
1. **`OVERVIEW` (`fov: 50°`):** Positioned at `[7.6092, 8.06, 12.776]` looking toward `[0, 3.2445, -6.6938]`, framing the entire auditorium, screen, and all 18 rows.
2. **`SEAT_SELECTION` (`fov: 45°`):** Elevated central vantage at `[0, 17.6275, 10.091]` looking directly at the seating bowl centroid `[0, 2.86, 0.425]` for picking individual seats across tiers.
3. **`FIRST_PERSON_PREVIEW` (`fov: 54°`):**
   - Derives eye position from the active selected synthetic seat (`[seat.x, seat.y + 0.78m, seat.z]`) looking directly at the screen center `[0, 4.3536, -15.3]`.
   - Locks `enablePan: false` and `enableZoom: false` with constrained azimuth (`±0.35π`) so the user can look around from their seat without flying through walls.
   - When no seat is selected, falls back deterministically (`usedFallbackSeat: true`) to the seating bowl center `[0, 3.64, 0.425]`.
4. **Floor-Clipping Protection:** All modes enforce `maxPolarAngle <= Math.PI / 2 - 0.05`, preventing the camera from moving beneath `Y = 0`.

---

## 9. Interaction Architecture & Domain Boundary

- **Pure Interaction Adapter (`SeatInteractionLayer.tsx`):**
  - `resolveSyntheticSeatFromInstanceId(instanceId, mapping)` validates integer bounds `0 <= instanceId < 432` and returns `{ instanceId, syntheticSeatId, seat }` or `null`.
  - `applyGrayboxInstanceHover(instanceId, mapping)` resolves the hovered `syntheticSeatId` or `null`.
  - `applyGrayboxInstanceClick(instanceId, mapping, currentSelectedIds)` toggles selection in a cloned `Set<string>`, ignoring `null`/`undefined`/out-of-bounds instance indices and drag-orbit events (`e.delta > 5`).
- **Empty-Space Miss Protection:** `<Canvas onPointerMissed>` clears only `hoveredSyntheticSeatId` and **never** modifies or clears `selectedSyntheticSeatIds`.
- **Domain Isolation:** Sprint 2.2's `selectionRules.ts` remains 100% untouched for real backend `ViewerSeatDto` / `ViewerSweetBoxPairDto` records. No fake backend DTOs are fabricated for graybox seats.

---

## 10. Store Integration

`src/features/viewer/store/viewerStore.ts` preserves all Sprint 2.2 server-snapshot properties and methods while adding isolated Sprint 2.3 state slices:
- **Server State (Sprint 2.2, untouched):** `viewerData`, `selectedSeatKeys`, `hoveredSeatKey`, `activeViewMode`, `isLoading`, `error`, `lastSelectionRejection`, `seatsByIdentity`, `seatsBySourceOrder`, `sweetBoxPairsByCode`, `duplicateSeatIdentities`, `selectionSummary`.
- **Graybox State (Sprint 2.3):** `grayboxFixture`, `selectedSyntheticSeatIds`, `hoveredSyntheticSeatId`.
- **Camera & Diagnostics UI State (Sprint 2.3):** `cameraMode`, `cameraResetCounter`, `showPerformanceStats`, `performanceMetrics`.

---

## 11. Performance Measurements & Methodology

- **Methodology:**
  - Seat geometry generation and instanced batching are measured directly via `ViewerPerformanceProbe` (`gl.info.render.calls`, `gl.info.render.triangles`, `gl.info.memory.geometries`) and verified structurally in unit tests.
  - Because automated Vitest tests run in JSDOM (a CPU DOM environment without a physical hardware WebGL GPU), no fabricated 60 FPS GPU benchmark is claimed from JSDOM.
- **Structural Rendering Efficiency:**
  - **Rendered Seats:** `432` seats.
  - **Seat Draw Calls:** `2` `THREE.InstancedMesh` draw calls total for all 432 seats (compared to 864–1,728 draw calls if rendered as individual meshes).
  - **Total Scene Draw Calls:** ~45 static draw calls (room walls, screen assembly, 18 floor risers, aisle markers) + 2 instanced seat draw calls = **~47 total draw calls** per on-demand frame.
  - **Frame Loop Policy:** `<Canvas frameloop="demand">` renders frames only on camera movement, hover change, selection toggle, or resize—yielding near-zero idle GPU load when stationary.

---

## 12. Resource Lifecycle & Cleanup

1. **Geometry & Material Disposal:** `createSeatGeometryParts()` disposes temporary box primitives immediately after merging and exposes `.dispose()` for the merged cushion/backrest and armrest `BufferGeometry` instances. `createSeatMaterialSet()` exposes `.dispose()` for both `MeshStandardMaterial` instances. Both are invoked in `useEffect` cleanup functions on `SeatInstanceBatch` unmount.
2. **Cursor & Event Cleanup:** `document.body.style.cursor` is reset to `"auto"` on pointer out and component unmount.
3. **WebGL Context Loss & Fallback (`ViewerCanvas.tsx`):** Listens for `webglcontextlost` on the renderer canvas and checks WebGL support before mounting `<Canvas>`, rendering a clean fallback panel with a recovery button if unavailable or lost.

---

## 13. Automated Test Results (`npm test`)

```text
 RUN  v2.1.9 C:/Users/anhsp/OneDrive/Desktop/ĐẶT VÉ 3D/cgv-mcp/frontend

 ✓ tests/coordinateSystem.test.ts (7 tests) 14ms
 ✓ tests/dtoCompatibility.test.ts (5 tests) 12ms
 ✓ tests/selectionRules.test.ts (8 tests) 20ms
 ✓ tests/apiClient.test.ts (7 tests) 107ms
 ✓ tests/viewerStoreAndApp.test.tsx (3 tests) 366ms
 ✓ tests/grayboxViewerEngine.test.tsx (13 tests) 591ms

 Test Files  6 passed (6)
      Tests  43 passed (43)
```

---

## 14. Typecheck, Lint & Production Build Results

- **TypeScript Typecheck (`npm run typecheck`):** `tsc --noEmit` exited with code `0` (`0` errors).
- **ESLint (`npm run lint`):** `eslint .` exited with code `0` (`0` errors, `0` warnings).
- **Production Build (`npm run build`):** `tsc --noEmit && vite build` succeeded in `6.63s` (`653` modules transformed into `dist/`).

---

## 15. Manual Verification Steps

To manually inspect the interactive 3D Graybox Auditorium Viewer in a desktop browser:
1. From `cgv-mcp/frontend/`, run `npm run dev` (no backend server is required for the graybox 3D engine).
2. Open `http://localhost:5173` in Chrome, Edge, or Firefox.
3. Click **"Open Placeholder Viewer Route"** (or **"Viewer Route (Placeholder)"** in the top navigation bar).
4. Confirm the 3D graybox auditorium renders with the front emissive screen at `-Z`, stepped risers, illuminated aisle markers, and 432 blue seats across 18 rows.
5. In **Overview** mode, orbit and zoom with the mouse; verify the camera cannot dip below the floor.
6. Click **"Seat Selection"** in the toolbar to move to the elevated seating-bowl camera preset.
7. Hover over seats to verify the cyan highlight, pointer cursor, and live **Hovered Seat** indicator (`GBX-Rxx-Sxx`) in the toolbar.
8. Click several seats to select and deselect them; verify emerald-green selection coloring, **Selected Seat Count**, and **Selected Synthetic IDs** update in the toolbar, and clicking empty space does not clear the selection.
9. Click **"First Person Preview"** to view the screen from `+0.78m` above the selected seat (or from the center fallback pose when no seat is selected).
10. Click **"Reset Camera"**, resize the browser window, navigate back to **Home** and return to the **Viewer Route**, and verify zero console errors or WebGL warnings.

---

## 16. Known Limitations (By Design for Sprint 2.3)

- **Procedural Graybox Only:** The auditorium and 432 synthetic seats are procedural graybox geometry (`GBX-R01-S01..GBX-R18-S24`). Real CGV `.glb` model loading, capability token refresh during GLB streaming, and real CGV `ViewerSeatDto` anchor binding belong to **Sprints 2.4–2.5**.
- **Bundle Size Advisory:** Including Three.js, R3F, and Drei produces a ~1,037 kB minified (~288 kB gzipped) main bundle; lazy route splitting (`React.lazy`) for the 3D canvas can be added in a subsequent optimization pass if desired.

---

## 17. Backend & Database Integrity Confirmation

Explicit confirmation: **Zero backend Python files (`src/app/`, `src/cgv_mcp/`), zero backend tests (`tests/`), zero Alembic migrations (`alembic/`), and zero PostgreSQL database tables were modified during Sprint 2.3.** No CGV API calls or booking operations were executed.
