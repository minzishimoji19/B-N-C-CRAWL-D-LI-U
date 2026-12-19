# CGV3D 3D Viewer UI Specification

## Verified foundation

The current viewer uses React Three Fiber and Drei. `ViewerCanvas` composes the canvas and fallback boundary; `RoomSceneRoot` owns room scene composition; `GlbRoom` loads an optional development/published GLB; `GrayboxRoom` is procedural fallback; static seats are rendered through instanced batches; `CameraController` and camera presets are separate from seat selection; `viewerStore` owns selection and camera state; `Seatmap2D` is the non-WebGL path.

The static layout and coordinate contract are authoritative. The UI must not move seats to match a screenshot.

## Desktop layout

Use a 16:9-ish viewer region with a contextual strip above and a floating control bar. Suggested layers:

```text
viewer shell
├── context header: movie / cinema / room / time
├── WebGL canvas or 2D fallback
├── top status: loading/error/fallback
├── left legend panel
├── bottom camera toolbar
└── right selection summary
```

The summary may collapse when no seat is selected. Panels must use pointer-events only on their controls so the canvas remains pickable.

## Camera modes

- Overview: room and screen framing.
- Seat Selection: elevated view that exposes rows and aisles.
- First Person Preview: from a selected seat toward the screen; if no seat is selected, use a documented default seat or remain in selection mode.
- Reset Camera: restores the active preset without clearing seats.

Orbit and zoom should have bounded distances and avoid camera entry into walls. Preset transitions should be interruptible and reduced-motion aware.

## Seat states

Available categories use current static categories: Standard, VIP and Sweetbox. Selected state uses red emissive/glow plus outline/summary. Hover state is brighter and labelled. Unavailable/sold is not a current product state; if a future backend supplies it, it needs an explicit DTO and should not be inferred from a static layout.

## Relationship to GLB

The GLB provides architecture and atmosphere only. Seat meshes remain separate and selectable. The renderer must use the existing model-local coordinates, no hidden centering/rotation/scaling, and must preserve selection when the GLB loads, fails, retries or is replaced. Shared cached geometry/materials must not be disposed unsafely.

## Mobile behavior

Use a shorter viewport, collapsible legend and bottom selection drawer. Keep camera controls to the most useful presets and provide a clear “Use 2D seat map” action. WebGL unavailable or low-capability devices must reach `Seatmap2D` without losing preferences.

## Performance and accessibility

Keep seats instanced, avoid per-seat React state, lazy-load nonessential assets, measure load/error times, and respect device pixel ratio limits. Provide equivalent keyboard-accessible 2D selection and live summary updates; a canvas-only interaction is insufficient.
