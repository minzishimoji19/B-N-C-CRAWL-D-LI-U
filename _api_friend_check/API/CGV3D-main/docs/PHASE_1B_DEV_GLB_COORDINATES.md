# Phase 1B Development GLB

Asset: `frontend/public/dev-assets/cgv3d-poc-auditorium.glb`

This is a deterministic development-only proof asset. It is not a CGV model
and must not be uploaded to production storage.

## Coordinate contract

- Handedness: right-handed
- Up: `+Y`
- Forward: `-Z`
- Unit: metre
- Origin convention: screen bottom centre
- Scene/root transform: identity

## Known geometry

- Bounding box: `min=(-9.9, -0.2, -14.55)`, `max=(9.9, 8.03, 8.35)` metres
- Overall room width: `19.8m` (derived from standard-auditorium bounds)
- Overall room height: `8.03m`
- Floor/room depth: `22.65m` from `z=-14.3` to `z=8.35`
- Floor centre: `(0, -0.1, -2.975)`, size `(19.8, 0.2, 22.65)`
- Screen front plane: `z=-14.3`, centre `(0, 3.8544, -14.425)`, size `(15.048, 6.4, 0.25)`
- Screen front normal: `+Z` (`[0, 0, 1]`)
- Screen bottom centre anchor: `(0, 0.6544, -14.3)`
- Screen centre anchor: `(0, 3.8544, -14.3)`
- Floor origin anchor: `(0, 0, 0)`
- Seating platform centre: `(0, 0.125, -0.675)`, size `(15.2, 0.25, 14.8)`

The GLB contains clearly named primitive development geometry for floor, screen,
left wall, right wall, ceiling and seating platform. It intentionally contains
no production seating model.

The frontend does not apply centering, scaling, rotation or hidden coordinate
conversion when rendering this asset.
