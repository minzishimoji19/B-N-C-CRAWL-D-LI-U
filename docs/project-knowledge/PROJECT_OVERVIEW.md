# Project Overview

## Scope and purpose

CGV-WB-3d is a Vietnamese React/Vite web application that helps a customer select a CGV movie, cinema, showtime, and seats with a 3D auditorium preview, then copies a discounted KTEA order message and opens Zalo. The root project is primarily a frontend; `_api_ref` is the backend source snapshot used by the `dev:all` launcher.

Evidence: `index.html:6-14`, `src/App.jsx:55-684`, `src/components/StepConfirmZalo.jsx:162-182`, `scripts/dev-all.mjs:8-9`.

## Main features

- Two booking modes: by movie and by cinema.
- Movie/cinema catalog loading from `/api/v1`, with static fallback data.
- Showtime filtering, date probing, 2D/special-format filtering, and cinema heat indicators.
- Static/real room-layout resolution from `public/data/real_room_layouts.json`.
- Interactive React Three Fiber auditorium with camera presets, seat selection, POV, VIP/Sweetbox zones, and 2D fallback UI.
- KTEA price presentation, combo selection, message preview/copy, and Zalo handoff.
- Vite development proxy plus image proxy and local trailer status middleware.

## Technology stack

- Frontend: React 18.3.1, Vite 6.x, Tailwind CSS 3.4.x, React Three Fiber 8.x, Drei 9.x, Three.js 0.169.0, lucide-react.
- Backend reference: FastAPI application, SQLAlchemy async database layer, Pydantic settings/schemas, `httpx`-style CGV adapter (dependency versions are not declared in this repository).
- Data: static JavaScript catalogs and JSON room layouts; backend models target PostgreSQL via `asyncpg`.
- External systems: CGV upstream API, Google Fonts, CGV image hosts, YouTube trailer URLs, Zalo.

## Current status

The frontend production build is verified: `npm run build` completed successfully and emitted `dist/`. No root test/lint/typecheck scripts exist. Runtime integration is not fully verified: ports 8000 and 5173 were closed during audit, and the backend launcher contains a machine-specific working directory. The UI deliberately falls back to static data when API calls fail. Realtime seat availability is explicitly disabled (`HAS_REALTIME_SEAT_API = false`).

## Understanding score

**78%**. The root frontend, its backend reference, API contracts, data models, and primary user flow are covered. The score is reduced because the backend dependency manifest/migration history is absent from `_api_ref`, live CGV/database behavior was not verified, and the root app has no automated tests.
