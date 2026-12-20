# Decisions and Assumptions

## Decisions discovered from code

- The product intentionally supports discounted 2D assistance and excludes most premium/3D formats (`src/services/cinemaApi.js:34-67`).
- The customer-facing completion action is copy-and-open-Zalo, not direct CGV checkout (`src/components/StepConfirmZalo.jsx:162-182`).
- Live API failure is user-visible and falls back to static catalog/showtimes; this is tracked through endpoint status listeners (`src/services/cinemaApi.js:112-261`).
- Static real-room layout data is preferred for the 3D viewer when room context matches (`src/config/cinemaFormats.js:217-375`).
- Backend is intended to be a separate FastAPI process on port 8000 behind Vite proxy on port 5173 (`vite.config.js:101-110`, `scripts/dev-all.mjs:38-55`).

## Unverified assumptions

- `_api_ref` is the canonical backend source for the root project; this is inferred from `scripts/dev-all.mjs`, but the directory name says “reference”.
- The backend Python environment has FastAPI, SQLAlchemy, asyncpg, Pydantic settings, HTTP client, and multipart dependencies installed; no manifest proves it.
- The deployed PostgreSQL schema matches the SQLAlchemy models; there are no migrations in `_api_ref`.
- CGV upstream response contracts and signature requirements remain compatible with current adapter code.
- GLB assets in `public/models` and `models` are valid in all target browsers.

## Questions requiring human confirmation

1. Should `_api_ref` be moved or made the canonical backend repository, and what is the intended deployment path?
2. Which database migration repository/environment owns the tables listed in `DATABASE.md`?
3. Is realtime seat availability intentionally out of scope, or is it the next required production milestone?
4. Should the frontend eventually create quotes/booking requests through the backend instead of Zalo handoff?
5. Which CGV credentials/secrets are provisioned in production, and how are they rotated?
6. Is the historical `_api_friend_check` tree relevant to current source, or should it be excluded from ongoing maintenance?
