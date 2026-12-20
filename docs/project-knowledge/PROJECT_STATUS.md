# Project Status

## A. Working and verified

- React/Vite source compiles and production build passes (`npm run build`).
- Single-page five-step UI is implemented in `src/App.jsx`.
- Static catalog, showtime, room layout, 3D rendering, seat selection, price calculation, clipboard, and Zalo handoff are implemented in source.
- Backend Python source is syntactically parseable.

## B. Implemented but not fully verified

- Live catalog and showtime integration (`src/services/cinemaApi.js`, `_api_ref/src/app/api/routes`): no live backend/upstream run was available.
- 3D room loading and GLB assets: build includes imports, but browser/WebGL runtime was not exercised.
- Backend database model/service architecture: source exists, but database connectivity/schema state is unknown.

## C. Incomplete or intentionally disabled

- Realtime seat availability and seat verification: disabled by `HAS_REALTIME_SEAT_API = false` (`src/services/cinemaApi.js:24-26`).
- Customer quote/booking request flow: backend source exists but root frontend uses Zalo handoff instead. The existing seatmap snapshot API is now exposed for the optional delayed sync flow.
- Automated tests and Python dependency/deployment manifests: absent from current root/reference snapshot.

## D. Known defects/blockers

| Issue | Evidence | Severity | Impact |
|---|---|---:|---|
| Backend launcher uses another machine's absolute path | `_api_ref/run-backend.ps1:1` | High | `npm run dev:all` cannot reliably start backend here |
| Launcher embeds DB connection credential | `_api_ref/run-backend.ps1:2` | High | Secret exposure and environment coupling |
| Admin key has a default value | `_api_ref/src/app/core/config.py:81` | High | Unsafe if deployed without override |
| Seat verify is a no-op | `src/services/cinemaApi.js:1803-1810` | High product risk | Availability is not authoritative |
| Large JS bundle | build output warning | Medium | Initial load/performance risk |
| Quote/booking routers not registered | `_api_ref/src/app/api/router.py:20-31` | Medium | quote/booking routes are unreachable through app; seatmap snapshots are registered for sync |

## E. Technical debt

- Large orchestration and rendering files.
- Static catalog and live normalization are coupled in one frontend service.
- No shared typed API contract between JS and Python schemas.
- No migration history in `_api_ref` despite SQLAlchemy models.

## F. External dependencies

CGV upstream availability/signing, PostgreSQL, Google Fonts, CGV image hosts, YouTube, and Zalo are all outside this repository and were not live-verified.
