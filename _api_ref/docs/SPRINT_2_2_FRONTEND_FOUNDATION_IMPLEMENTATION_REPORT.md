# SPRINT 2.2 — FRONTEND FOUNDATION & DOMAIN LOGIC IMPLEMENTATION REPORT

**Project:** CGV 3D Booking Assistance Platform  
**Sprint:** 2.2 — Frontend Foundation & Domain Logic  
**Date:** 2026-11-23  
**Status:** COMPLETE & VERIFIED  
**Frontend Root:** `cgv-mcp/frontend/`  
**Backend & Database Modification Status:** ZERO CHANGES (Strictly read-only inspection of backend & DB)  

---

## 1. Executive Summary

Sprint 2.2 establishes the production-grade React + TypeScript + Vite frontend foundation under `cgv-mcp/frontend/`, implementing:

1. **Strict TypeScript & Tooling Configuration:** Configured with `strict: true`, `noUncheckedIndexedAccess: true`, `exactOptionalPropertyTypes: true`, ESLint 9 flat config (`@typescript-eslint/no-explicit-any: "error"`), Prettier, Vitest, and React Testing Library.
2. **Centralized Envelope-Aware API Client (`src/lib/api/apiClient.ts`):** Parses FastAPI `{ data, meta }` and `{ error, meta }` envelopes, preserves `request_id` from `meta.request_id` and `X-Request-ID`, supports `AbortSignal`, enforces `cache: "no-store"` on viewer descriptor requests, and never converts backend errors into empty successful responses.
3. **Capability URL Resolution & Token Redaction (`src/lib/utils/urlRedaction.ts`):** Validates relative viewer `asset_url` values strictly against `/api/v1/assets/room-model-versions/`, resolves them against the configured API origin without mutating query parameters, and scrubs `?token=` / `&token=` from error and log strings.
4. **Exact Backend DTO Contracts (`src/features/*/types/*.dto.ts`):** Mirrors the actual FastAPI Pydantic schemas (`src/app/schemas/viewer.py`, `src/app/schemas/seatmap_snapshots.py`, `src/app/schemas/catalog.py`) including exact nullability, enum literals, and the distinction between `ViewerSeatDto` (`seats[]`) and `SeatPositionDto` (`rows[].positions[]` with `is_placeholder`).
5. **Pure Seat-Selection & Pricing Domain Logic (`src/features/viewer/domain/selectionRules.ts`):** Enforces placeholder rejection, unmapped 2D real-seat selection eligibility, atomic Sweet Box couple selection via `seat_identities`, single-counted `selling_pair_price`, and integer VND totals without seat reservation or hold semantics.
6. **Pure Coordinate Validation & Quaternion Normalization (`src/features/viewer/domain/coordinateSystem.ts`):** Validates glTF/Three.js right-handed (`+Y` up, `-Z` forward, `METERS`, `MODEL_LOCAL`, `UNIT_QUATERNION_XYZW`) transforms using pure TypeScript math without prematurely adding Three.js dependencies.
7. **Viewer State Store (`src/features/viewer/store/viewerStore.ts`) & Initial App Shell (`src/app/App.tsx`):** Separates immutable server snapshot data from transient UI selection/hover/view-mode state and provides a clean bootable shell with live API connectivity verification and placeholder viewer route navigation.

---

## 2. Implemented Directory Structure

```text
cgv-mcp/frontend/
├── .env.example
├── .prettierrc
├── eslint.config.js
├── index.html
├── package.json
├── package-lock.json
├── tsconfig.json
├── vite.config.ts
├── public/
│   └── favicon.svg
├── src/
│   ├── main.tsx
│   ├── vite-env.d.ts
│   ├── app/
│   │   ├── App.tsx
│   │   ├── router.tsx
│   │   └── providers/
│   │       └── AppProviders.tsx
│   ├── components/
│   │   ├── common/
│   │   │   └── BookingAssistanceDisclaimer.tsx
│   │   └── layout/
│   │       └── AppLayout.tsx
│   ├── features/
│   │   ├── catalog/
│   │   │   ├── api/
│   │   │   │   └── catalogApi.ts
│   │   │   └── types/
│   │   │       └── catalog.dto.ts
│   │   ├── showtimes/
│   │   │   ├── api/
│   │   │   │   └── showtimesApi.ts
│   │   │   └── types/
│   │   │       └── showtime.dto.ts
│   │   └── viewer/
│   │       ├── api/
│   │       │   └── viewerApi.ts
│   │       ├── components/
│   │       │   └── ViewerRoutePlaceholder.tsx
│   │       ├── domain/
│   │       │   ├── coordinateSystem.ts
│   │       │   └── selectionRules.ts
│   │       ├── hooks/
│   │       │   └── useViewerStore.ts
│   │       ├── store/
│   │       │   └── viewerStore.ts
│   │       └── types/
│   │           └── viewer.dto.ts
│   ├── lib/
│   │   ├── api/
│   │   │   └── apiClient.ts
│   │   ├── config/
│   │   │   └── env.ts
│   │   └── utils/
│   │       └── urlRedaction.ts
│   └── styles/
│       └── index.css
└── tests/
    ├── setup.ts
    ├── apiClient.test.ts
    ├── coordinateSystem.test.ts
    ├── dtoCompatibility.test.ts
    ├── selectionRules.test.ts
    ├── viewerStoreAndApp.test.tsx
    └── fixtures/
        └── backendFixtures.ts
```

---

## 3. Exact Dependency & Toolchain Versions

| Package | Category | Configured Version (`package.json`) | Resolved Version |
| :--- | :--- | :--- | :--- |
| **Node.js / npm** | Runtime | `v24.19.0` / `11.17.0` | `v24.19.0` / `11.17.0` |
| `react` | Runtime Dependency | `^18.3.1` | `18.3.1` |
| `react-dom` | Runtime Dependency | `^18.3.1` | `18.3.1` |
| `typescript` | Dev Dependency | `^5.7.2` | `5.9.3` |
| `vite` | Dev Dependency | `^6.0.6` | `6.4.6` |
| `@vitejs/plugin-react` | Dev Dependency | `^4.3.4` | `4.7.0` |
| `vitest` | Dev Dependency | `^2.1.8` | `2.1.9` |
| `jsdom` | Dev Dependency | `^25.0.1` | `25.0.1` |
| `@testing-library/react` | Dev Dependency | `^16.1.0` | `16.3.2` |
| `@testing-library/jest-dom` | Dev Dependency | `^6.6.3` | `6.9.1` |
| `@testing-library/user-event` | Dev Dependency | `^14.5.2` | `14.6.1` |
| `eslint` | Dev Dependency | `^9.17.0` | `9.39.5` |
| `typescript-eslint` | Dev Dependency | `^8.19.0` | `8.50.0` |
| `prettier` | Dev Dependency | `^3.4.2` | `3.8.3` |

*(No Three.js, React Three Fiber, Drei, or external UI widget libraries were installed in Sprint 2.2, per scope constraints.)*

---

## 4. API Endpoints Integrated

| Function | HTTP Method & Path | Request / Query Contract | Response DTO | Caching & Special Behavior |
| :--- | :--- | :--- | :--- | :--- |
| `fetchCinemas()` | `GET /api/v1/cinemas` | None | `CinemaListDataDto` | Standard GET; never triggers snapshot creation. |
| `fetchMovies()` | `GET /api/v1/movies` | None | `MovieListDataDto` | Standard GET; never triggers snapshot creation. |
| `fetchShowtimesByCinema(cinemaId, date)` | `GET /api/v1/showtimes/by-cinema/{cinema_id}?date=YYYY-MM-DD` | Path `cinema_id`, query `date` | `ShowtimeListDataDto` | URL-encodes `cinema_id`; never triggers snapshot creation. |
| `fetchShowtimesByMovie(movieSku, date)` | `GET /api/v1/showtimes/by-movie/{movie_sku}?date=YYYY-MM-DD` | Path `movie_sku`, query `date` | `ShowtimeListDataDto` | Uses movie `sku` per `src/app/api/routes/showtimes.py`. |
| `createSeatmapSnapshot(payload)` | `POST /api/v1/seatmap-snapshots` | `CreateSeatMapSnapshotRequestDto` | `SeatMapSnapshotDto` | Invoked only when entering seat selection for a showtime. |
| `fetchViewerDescriptor(snapshotId)` | `GET /api/v1/seatmap-snapshots/{snapshot_id}/viewer` | Path `snapshot_id` | `ViewerDataDto` | Enforces `cache: "no-store"` automatically on every call. |

---

## 5. DTO-to-Backend Compatibility Evidence

All DTOs in `src/features/viewer/types/viewer.dto.ts`, `src/features/catalog/types/catalog.dto.ts`, and `src/features/showtimes/types/showtime.dto.ts` were verified against the backend Python schemas:

1. **`SeatIdentitySource` Literal Union:** Matches `src/app/integrations/cgv/normalized_models.py` (`"AREACODE" | "FALLBACK" | "UNIDENTIFIABLE"`).
2. **Distinct `ViewerSeatDto` (`seats[]`) vs. `SeatPositionDto` (`rows[].positions[]`):**
   - `SeatPositionDto` matches `SeatPositionSchema` in `src/app/schemas/seatmap_snapshots.py`, using `is_placeholder: boolean` (not `is_seat`), `seat_id`, `source_seat_id`, `row`, and `seat_status`.
   - `ViewerSeatDto` matches `ViewerSeatSchema` in `src/app/schemas/viewer.py`, using `seat_identity`, `cgv_seat_id`, `row_label`, `seat_number`, `availability_status`, `mapping_status`, `anchor_id`, `anchor_key`, `position`, and `rotation`.
   - Both types share `source_order: number`, enabling $O(1)$ joining via `seatsBySourceOrder`.
3. **Sweet Box Pair Contract (`ViewerSweetBoxPairDto`):** Includes both `seat_ids: readonly [string, string]` and `seat_identities: readonly [string, string]`, `original_pair_price`, `pair_delta`, `selling_pair_price`, `currency`, `mapped_seat_count`, and `all_seats_mapped`.
4. **Nullable Fields Preserved:** Unmapped seats (`mapping_status: "UNMAPPED" | "INVALID_IDENTITY"`) have `anchor_id: null`, `anchor_key: null`, `position: null`, `rotation: null`, and `mapping_confidence: null`. Unresolved room contexts and unavailable 3D models preserve `null` on all optional fields.

---

## 6. Domain Logic Decisions

### 6.1 Seat Selection & Sweet Box Rules (`selectionRules.ts`)
- **No Reservation / Hold Semantics:** Selection is a pure local UI state for preparing a manual booking request. No `reserveSeat`, `holdSeat`, or `confirmSeat` functions exist.
- **2D Unmapped Seat Eligibility:** `evaluateSingleSeatEligibility()` validates `seat_identity`, `availability_status === "AVAILABLE"`, `is_selectable === true`, `is_priced === true`, and non-negative integer `selling_price`. It intentionally does **not** require `mapping_status === "MAPPED"` or a non-null 3D `position`, allowing eligible unmapped seats to be selected via the 2D layout.
- **Sweet Box Atomic Pair Validation:** `validateSweetBoxPair()` resolves pairs strictly via `pair.seat_identities` in `seatsByIdentity` (never row-local `cgv_seat_id`), verifies both identities are distinct and non-empty, verifies both member seats share `pair.couple_code` and independently satisfy eligibility, and toggles both members atomically.
- **Single-Counted Pair Pricing:** `computeSelectionSummary()` partitions selected keys into verified Sweet Box pairs and ordinary seats, adding `pair.selling_pair_price` (and `original_pair_price`, `pair_delta`) **once per `couple_code`**, preventing double counting or per-seat price multiplication.

### 6.2 Coordinate Validation & Quaternion Normalization (`coordinateSystem.ts`)
- `toThreeTransform()` validates that `position` has finite numeric `{ x, y, z }` and `rotation` has exact 4 finite numeric quaternion components `{ x, y, z, w }` (`UNIT_QUATERNION_XYZW`).
- Rejects `null`, `undefined`, malformed component counts, `NaN`, `Infinity`, and zero-length quaternions ($\lVert q \rVert^2 \le 10^{-12}$).
- Normalizes valid quaternions to unit length while leaving `position` coordinates (`x, y, z` in model-local meters) untouched.
- `resolveSeatThreeTransform()` rejects any seat whose `mapping_status !== "MAPPED"`, never inventing `[0, 0, 0]` for unmapped seats.

---

## 7. Verification Results (Typecheck, Lint, Tests & Build)

### 7.1 TypeScript Typecheck (`npm run typecheck`)
```text
> cgv-3d-booking-frontend@0.1.0 typecheck
> tsc --noEmit
(Exited with code 0 — 0 errors)
```

### 7.2 ESLint (`npm run lint`)
```text
> cgv-3d-booking-frontend@0.1.0 lint
> eslint .
(Exited with code 0 — 0 errors, 0 warnings)
```

### 7.3 Vitest Unit & Component Tests (`npm test`)
```text
 RUN  v2.1.9 C:/Users/anhsp/OneDrive/Desktop/ĐẶT VÉ 3D/cgv-mcp/frontend

 ✓ tests/dtoCompatibility.test.ts (5 tests) 141ms
 ✓ tests/coordinateSystem.test.ts (7 tests) 179ms
 ✓ tests/selectionRules.test.ts (8 tests) 239ms
 ✓ tests/apiClient.test.ts (7 tests) 743ms
 ✓ tests/viewerStoreAndApp.test.tsx (3 tests) 2809ms

 Test Files  5 passed (5)
      Tests  30 passed (30)
```

### 7.4 Production Build (`npm run build`)
```text
> cgv-3d-booking-frontend@0.1.0 build
> tsc --noEmit && vite build

vite v6.4.6 building for production...
✓ 40 modules transformed.
dist/index.html                   0.47 kB │ gzip:  0.30 kB
dist/assets/index-BnzU2p83.css    2.18 kB │ gzip:  0.80 kB
dist/assets/index-Dn_T2Ced.js   167.69 kB │ gzip: 53.48 kB
✓ built in 10.23s
```

---

## 8. Unresolved Issues & Backend/Database Integrity Confirmation

- **Unresolved Issues:** None. All Sprint 2.2 acceptance criteria are met.
- **Backend & Database Integrity Confirmation:** No backend Python files (`src/app/`, `src/cgv_mcp/`), backend tests (`tests/`), Alembic migrations (`alembic/`), or PostgreSQL database schemas were modified during Sprint 2.2. No live CGV booking or order operations were performed.
