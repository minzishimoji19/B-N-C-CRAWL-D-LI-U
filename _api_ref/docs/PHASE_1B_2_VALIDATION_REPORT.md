# CGV3D Phase 1B.2 — Coordinate, Camera & Interaction Validation

Date: 2026-12-16

## Scope

This validation covers the Phase 1A/1B GLB renderer, the development GLB,
static seat layout, camera presets, selection store and existing fallback path.
No backend, database, migration, dependency or product-flow changes were made.

## Evidence classification

- **Verified by source/static analysis:** coordinate values, layout values,
  camera math, selection-store isolation and resource-lifecycle behavior.
- **Verified by automated tests:** TypeScript, focused viewer tests and asset
  contract tests.
- **Observed in browser:** the debug page loaded and displayed the existing
  viewer controls with four selected seats preserved.
- **Not verified in browser:** successful GLB rendering, visual alignment,
  GLB retry, asset replacement and pointer selection on the GLB. The active
  Chrome tab was the procedural graybox build and DevTools reported a lost Vite
  connection, so it is not valid GLB evidence.

## 1. Coordinate validation

### Development GLB contract

The generated asset declares:

- Right-handed coordinates.
- `+Y` up.
- `-Z` as the model forward convention.
- Metres as units.
- Screen-bottom-centre origin convention.
- Screen centre `(0, 5, -8)`.
- Screen front normal `+Z`.
- Floor origin `(0, 0, 0)`.
- Seating platform centre `(0, 0.7, 3)`.
- Bounding box `(-9.125, -0.45, -9.125)` to `(9.125, 8.125, 15.0)`.

The GLB binary header and JSON extras were parsed successfully. No hidden
frontend centering, rotation or scaling is applied.

### Existing static layout

The default `standard-auditorium` layout uses:

- 14 rows × 20 seats.
- First row `z=-7.5`.
- Row spacing `1.05m`.
- Last row `z=6.15`.
- Screen plane `z=-14.3` (`firstRowZ - 6.8`).
- Screen-facing direction `+Z`.
- Row elevation from `y=0.25` through `y=3.63`.
- Seating centre approximately `(0, 2.34, -0.675)`.

### Alignment result

The development GLB does **not** currently align with the default static seat
layout:

- GLB screen: `z=-8`; static layout screen: `z=-14.3`.
- GLB seating platform centre: `z=3`; static seating centre: approximately
  `z=-0.675`.
- GLB width: approximately `18.25m`; standard static room width is approximately
  `19.8m`.
- GLB floor depth is approximately `24m`; the standard graybox room spans a
  different front/rear range.

This is a **High severity integration issue**. It means the GLB can render as a
valid model while seats appear displaced relative to the screen/platform. The
correct fix is to regenerate or author the development/production asset against
the existing layout contract, not to alter seat coordinates or add hidden
transforms.

## 2. Camera validation

Source-level findings:

- `OVERVIEW` uses an elevated rear-diagonal position and targets the auditorium
  centre.
- `SEAT_SELECTION` uses an elevated position over the seating bowl.
- `FIRST_PERSON_PREVIEW` uses the selected seat plus `0.78m` eye height and
  targets the screen centre.
- `Reset Camera` increments the store reset counter and does not change seat
  selection.
- Polar-angle limits prevent the camera from dipping below the floor plane.
- First-person mode disables zoom and pan but still allows bounded rotation.

Browser-observed:

- The debug page exposed Overview, Seat Selection, First Person Preview and
  Reset Camera controls.
- The current page was the procedural graybox viewer, not a confirmed GLB view.

Not browser-verified:

- Actual GLB framing.
- Wall/ceiling clipping.
- First-person view through the GLB.
- Narrow viewport behavior.

## 3. Seat interaction validation

Source and automated-test findings:

- `StaticSeatInstanceBatch` maps `instanceId` to `seatId` through the static
  layout mapping.
- Click toggles the selected seat.
- Repeated click removes it.
- Multiple selection is represented by `selectedSeatIds`.
- Selection summary is recomputed after every toggle.
- Camera state is separate from selection state.
- GLB failure/retry is separate from `ViewerStore` selection state.
- Asset identity remount uses `versionId + sha256`, not selection state.
- 2D and 3D selection share the same store.

Browser-observed:

- The page displayed four selected synthetic seats:
  `GBX-R02-S11`, `GBX-R10-S18`, `GBX-R13-S16`, `GBX-R07-S14`.
- The selection count was `4`.
- Camera controls and “Bỏ chọn tất cả” were visible.

This confirms the loaded browser page preserved selection, but it does not
confirm interaction specifically over the GLB mesh.

## 4. GLB/seat relationship

The current GLB and current static layout are not co-registered. The mismatch
is caused by asset geometry values, not by an implicit transform in
`RoomSceneRoot` or `StaticSeatInstanceBatch`.

No seat data or mapping was changed during this phase.

Recommended correction before Phase 1C:

1. Keep the existing static layout as the authority for seat coordinates.
2. Regenerate the dev GLB around the standard layout bounds and screen plane.
3. Revalidate screen, platform, aisle and wall clearance numerically.
4. Only then validate visual browser alignment.

## 5. Performance and lifecycle

### Confirmed behavior

- Viewer uses `frameloop="demand"`.
- Seats render through two instanced batches.
- The GLB scene is cloned before rendering.
- `dispose={null}` prevents R3F from disposing shared cached resources.
- Automatic `useGLTF.clear(url)` on unmount is not used.
- This avoids evicting a cache entry that another consumer may still reference.
- Asset replacement remounts the GLB component using a version/checksum key.

### Limitations

- No browser FPS or draw-call measurement was captured for the GLB.
- No memory profile was captured during asset replacement.
- Cache eviction is not yet reference-counted; long sessions with many unique
  versions may retain loader cache entries.
- Existing test warning remains:
  `Multiple instances of Three.js being imported.`

## 6. Verified issues and severity

| Severity | Issue | Evidence | Recommendation |
|---|---|---|---|
| High | Dev GLB screen/seating coordinates do not match standard static layout | `z=-8` GLB screen vs `z=-14.3` static screen; seating centres also differ | Regenerate asset against the existing layout contract; do not alter seat data |
| High | Browser GLB success is not currently proven | Active tab showed procedural graybox; DevTools reported Vite connection loss | Re-run with a stable Vite process and confirm GLB-specific visual/runtime evidence |
| Medium | Debug page title still says “Procedural Graybox Engine” | `ViewerRoutePlaceholder.tsx` | Update copy only when GLB/static/graybox modes are intentionally exposed |
| Medium | No measured GLB runtime performance evidence | No stable GLB browser session | Capture FPS, draw calls, triangles and memory during next validation |
| Low | Three.js multi-instance warning persists in tests | Focused viewer test output | Investigate module identity separately; no package upgrade yet |

## 7. Tests

The following tests passed before this report was created:

- `roomAsset.test.ts`: 3 passed.
- `grayboxViewerEngine.test.tsx`: 13 passed.
- `seatInteractionIntegration.test.tsx`: 5 passed.
- `webglLifecycle.test.tsx`: 7 passed.
- Total focused tests: 28 passed.
- TypeScript typecheck: passed.
- Frontend production build: passed.

Existing warnings were recorded separately and were not newly introduced by
this validation report.

## 8. Files changed in this phase

- `docs/PHASE_1B_2_VALIDATION_REPORT.md`

No application source, asset, layout, backend or database file was changed in
Phase 1B.2.

## 9. Recommendation for Phase 1C

**Not ready for Phase 1C production auditorium modeling.**

The renderer architecture and selection isolation are suitable, but the
development GLB must first be regenerated to match the static layout coordinate
contract, and a stable browser session must verify actual GLB rendering,
camera behavior, fallback/retry and selection preservation.
