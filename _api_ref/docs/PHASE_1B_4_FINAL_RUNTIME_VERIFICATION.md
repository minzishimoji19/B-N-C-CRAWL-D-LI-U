# CGV3D Phase 1B.4 — Final Runtime & Test Verification

Date: 2026-12-16

## Final status

Automated frontend verification passes. Actual browser GLB verification remains **blocked** by the local runtime environment, so Phase 1B is **not declared complete**.

## Test configuration audit

`frontend/vite.config.ts` configures `include: ["tests/**/*.test.{ts,tsx}"]`.

The actual test files are:

```text
tests/apiClient.test.ts
tests/coordinateSystem.test.ts
tests/customerBookingJourney.test.tsx
tests/dtoCompatibility.test.ts
tests/grayboxViewerEngine.test.tsx
tests/homeCatalogStrictMode.test.tsx
tests/roomAsset.test.ts
tests/seatInteractionIntegration.test.tsx
tests/viewerStoreAndApp.test.tsx
tests/webglLifecycle.test.tsx
```

Correct command executed:

```powershell
cd frontend
npm test -- --run
```

Result: **10 test files passed, 58 tests passed, 0 failed, 0 skipped**.

The earlier `src/features/viewer/__tests__` path was invalid for this repository and was not used again. The passing tests cover room asset parsing, coordinate conventions, viewer lifecycle, graybox behavior, seat interaction, store/app integration, catalog lifecycle, API client behavior, DTO compatibility, and the customer-to-Zalo flow. Existing tests still emit `Multiple instances of Three.js being imported.` in several R3F suites; it did not fail the run.

## GLB loading path audit

The development asset is selected only when `import.meta.env.DEV === true` and `VITE_CGV3D_DEV_GLB === "true"`. The asset path is `/dev-assets/cgv3d-poc-auditorium.glb`. Production asset URL validation remains in place. No backend or database changes were made.

## Browser evidence

Required browser evidence could not be captured in this environment.

Observed facts:

- The existing Chrome page was reachable at `http://127.0.0.1:5173/debug/viewer` but displayed `3D Cinema Auditorium Viewer (Procedural Graybox Engine)`.
- The page exposed the expected camera controls and showed selected seats, but this does not prove GLB mounting.
- The browser console/session reported Vite connection loss and polling.
- Port 5173 was reported by Vite as already in use, while shell HTTP probes to the listener timed out.
- A separate Vite process printed “ready” on port 5174, but shell and in-app-browser probes to port 5174 timed out.

The following are therefore **unverified**: HTTP 200 for the GLB in the browser session, browser GLTF parsing, `GlbRoom` mount, visual distinction from graybox, absence of runtime GLTF errors, GLB interaction, and browser fallback/retry.

No browser success claim is made.

## Interaction results

Automated interaction tests passed, including selection synchronization, summary updates, and store behavior. The visible graybox browser page also showed camera controls and selected-seat state. Because the corrected GLB was not visibly mounted in a stable browser session, selection, camera preservation, fallback, retry, and replacement over the GLB remain pending.

## Remaining issues

1. **High — browser runtime proof unavailable.** The local Vite listener is inconsistent across shell and browser contexts, and port 5173 is reported as occupied but is not responsive.
2. **Medium — GLB-specific interaction is unverified.** Existing automated tests validate store and viewer integration, not a real browser-rendered GLB.
3. **Low — Three.js duplicate-instance warning persists.** It is non-fatal in the complete test run and should be addressed separately with dependency evidence.

## Exact files changed for Phase 1B.4

- `docs/PHASE_1B_4_FINAL_RUNTIME_VERIFICATION.md`

No source, test, backend, database, migration, dependency, or static seat-layout files were modified in this phase.

## Developer capture procedure

```powershell
cd frontend
$env:VITE_CGV3D_DEV_GLB = "true"
npm run dev -- --host 127.0.0.1 --port 5173
```

Open `http://127.0.0.1:5173/debug/viewer` in the same Windows browser context. In DevTools Network, reload and confirm `/dev-assets/cgv3d-poc-auditorium.glb` returns 200. In Console, confirm no GLTF error. Then execute seat selection, camera, fallback, retry, and replacement checks while the GLB is visibly mounted and save screenshots plus Network/Console evidence.

Until that produces evidence, Phase 1C should not begin.
