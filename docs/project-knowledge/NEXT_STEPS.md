# Next Steps

## P0 — make the runnable system deterministic

1. Replace the absolute path and embedded database credential in `_api_ref/run-backend.ps1` with script-relative paths and environment/secret-store configuration.
2. Add a backend dependency manifest and an explicit migration/bootstrap strategy; verify the PostgreSQL schema against the SQLAlchemy models.
3. Register or explicitly deprecate the quote, booking-request, snapshot, and admin routers in `_api_ref/src/app/api/router.py`.
4. Decide and document whether the customer flow is Zalo-assisted only or must call the backend booking lifecycle.

## P1 — correctness and operational safety

1. Implement an authoritative seat snapshot/hold/verification contract, then change `HAS_REALTIME_SEAT_API` only after integration tests prove it.
2. Add API contract tests for catalog, showtimes, room resolution, failure fallback, and upstream 502/503 behavior.
3. Remove unsafe production defaults for administrative authentication and verify secret redaction/logging.
4. Run browser/WebGL smoke tests for all five steps, GLB loading, seat selection, clipboard, and Zalo handoff.

## P2 — maintainability/performance

1. Split `cinemaApi.js`, `App.jsx`, `CinemaRoom.jsx`, and `SeatGrid.jsx` by responsibility.
2. Add typed/shared schemas or generated API clients to reduce JS/Python contract drift.
3. Code-split the 3D viewer and consider manual chunks; the current production bundle triggers Vite’s >500 kB warning.
4. Add CI for build, lint, tests, Python syntax/import checks, and migration validation.

## Suggested sequence

```mermaid
flowchart LR
  A[Fix launcher and secrets] --> B[Make backend environment reproducible]
  B --> C[Verify migrations and route registration]
  C --> D[Define authoritative seat contract]
  D --> E[Add journey/API/WebGL tests]
  E --> F[Refactor and optimize]
```
