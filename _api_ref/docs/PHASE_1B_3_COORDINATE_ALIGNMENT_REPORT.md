# CGV3D Phase 1B.3 — Coordinate Alignment & GLB Runtime Proof

Date: 2026-12-16

## Executive result

The development GLB was regenerated from the authoritative `standard-auditorium` source layout and passes the numerical alignment checks. The browser proof is **incomplete**: the available local browser session was disconnected from Vite and displayed the procedural graybox viewer, so successful GLB parsing, mounting, and interaction over the GLB were not claimed.

Phase 1C readiness: **not ready** until a stable browser session proves the actual GLB request, scene mount, and seat interaction.

## Source-of-truth values

Derived from `frontend/src/features/viewer/layout/staticCinemaLayout.ts` and the existing graybox bounds calculation:

| Value | Source-derived value |
|---|---:|
| Rows / seats per row | 14 / 20 |
| Seat spacing | 0.62 m |
| Row spacing | 1.05 m |
| First row Z | -7.50 m |
| Screen plane Z | -14.30 m |
| Last row Z | 6.15 m |
| Rear wall Z | 8.35 m |
| Seat elevation range | 0.25–3.63 m |
| Room width / height / depth | 19.80 / 8.03 / 22.65 m |
| Seat footprint X bounds | -7.45 to 7.45 m |
| Seating center | (0, 2.34, -0.675) |
| Screen normal | +Z |
| Floor top | Y = 0 |

The seat renderer remains authoritative. No seat coordinates, row mappings, or selection logic were changed.

## Original versus corrected GLB

The previous development asset used an approximately 18.25 m room, screen Z ≈ -8 m, and a seating-platform center around Z = 3 m. Those values did not correspond to the standard layout.

The corrected asset now uses:

| Contract | Corrected value |
|---|---:|
| Bounding box min | (-9.90, -0.20, -14.55) m |
| Bounding box max | (9.90, 8.03, 8.35) m |
| Floor | center (0, -0.10, -2.975), size (19.80, 0.20, 22.65) |
| Screen front plane | Z = -14.30 m |
| Screen | center (0, 3.8544, -14.425), size (15.048, 6.40, 0.25) |
| Screen normal | (0, 0, 1) |
| Seating platform | center (0, 0.125, -0.675), size (15.20, 0.25, 14.80) |
| Wall inner X | ±9.775 m |
| Ceiling top | Y = 8.03 m |

The model remains right-handed, +Y-up, metre-based, with -Z as the model-forward direction toward the screen. No runtime centering, rotation, or scaling was added.

## Automated coordinate verification

`node scripts/verify_dev_glb_alignment.mjs` passed after regeneration. It verifies the GLB header, screen plane and normal, floor elevation, seating center, room bounds, seat footprint, and wall clearance. The observed results were:

```text
screenPlaneZ: -14.3
screenNormal: [0, 0, 1]
floorTopY: 0
bounds: [-9.9, -0.2, -14.55] → [9.9, 8.03, 8.35]
seatFootprintX: [-7.45, 7.45]
wallInnerX: 9.775
seatingCenter: [0, 2.34, -0.675]
```

The detailed contract is also recorded in `docs/PHASE_1B_DEV_GLB_COORDINATES.md`.

## Browser runtime evidence

The existing Chrome session opened the debug route and exposed the expected camera controls: Overview, Seat Selection, First Person Preview, Reset Camera, and diagnostics. It also displayed selected synthetic seats and a selection count, demonstrating that the viewer shell and store are present.

However, this is not sufficient GLB proof. During validation:

- Vite reported `server connection lost. Polling for restart...`.
- The debug page still identified itself as the procedural graybox viewer.
- A stable HTTP 200 request for `/dev-assets/cgv3d-poc-auditorium.glb` was not captured.
- GLTF parsing and active GLB scene mounting were not observed in the browser.
- Seat interaction while the corrected GLB was visibly mounted was therefore not verified.
- Failure/fallback/retry and asset replacement were not browser-verified over the GLB.

Accordingly, no browser success claim is made for the completion criteria.

## Camera and interaction assessment

Source inspection confirms that camera presets and the selection store are separate from the room asset renderer, and the GLB component does not mutate seat positions or selection state. The browser session showed the controls and existing selection summary, but the following remain pending in a stable GLB session:

- all four camera presets with the GLB visible;
- orbit and zoom;
- select, deselect, and multi-select seats over the GLB;
- preservation through retry, fallback, and asset replacement.

## Lifecycle and performance findings

`GlbRoom` clones the loaded scene and uses `dispose={null}`. This is appropriate for the current Drei `useGLTF` cache model: geometry and materials can be shared with cached resources, so unconditional disposal on unmount would risk invalidating another consumer. Viewer asset identity changes are handled through a keyed remount; the seat store is outside that lifecycle.

The production build completed, but this phase did not establish a browser frame-rate or loading-time measurement. The build retains the existing large JavaScript chunk warning (about 1.16 MB before gzip); this is recorded as an existing performance concern, not a Phase 1B.3 regression.

## Test results

- `node scripts/verify_dev_glb_alignment.mjs`: **PASS**.
- Frontend `npm run typecheck`: **PASS**.
- Frontend focused Vitest command: **NOT EXECUTED BY PROJECT CONFIGURATION** — the configured include pattern is `tests/**/*.test.{ts,tsx}`, while the requested `src/features/viewer/__tests__` paths contain no matching test files; Vitest exited with “No test files found”.
- Frontend `npm run build`: **PASS**, with the existing chunk-size warning.
- Browser GLB runtime proof: **NOT VERIFIED** because the local Vite session was disconnected and the visible page was the graybox viewer.

## Files changed in this phase

- `scripts/generate_dev_glb.mjs` — aligned generated geometry to the source layout.
- `scripts/verify_dev_glb_alignment.mjs` — added numerical GLB/layout verification.
- `frontend/public/dev-assets/cgv3d-poc-auditorium.glb` — regenerated development-only asset.
- `docs/PHASE_1B_DEV_GLB_COORDINATES.md` — updated coordinate contract.
- `docs/PHASE_1B_3_COORDINATE_ALIGNMENT_REPORT.md` — this report.

No backend, database, migration, seat-layout, or product-flow files were changed.

## Remaining limitations and next step

The development asset is intentionally primitive and is not a production auditorium model. The principal remaining blocker is runtime evidence, not numerical alignment.

Next step: start one stable Vite process with `VITE_CGV3D_DEV_GLB=true`, open `/debug/viewer`, capture the network 200 response and console-free GLTF mount, then execute the camera and seat interaction matrix. Only after those observations pass should Phase 1C production auditorium modeling be approved.
