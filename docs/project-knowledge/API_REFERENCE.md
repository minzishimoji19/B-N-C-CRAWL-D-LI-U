# API Reference

## Frontend-consumed contract

| Method | Endpoint | Used by | Notes |
|---|---|---|---|
| GET | `/health` | `checkBackendHealth` | Root health check; derived from `/api/v1` base |
| GET | `/api/v1/movies` | `fetchMovies` | Normalized catalog; fallback to static movies |
| GET | `/api/v1/cinemas` | `fetchCinemas` | Normalized catalog; fallback to static cinemas |
| GET | `/api/v1/showtimes/by-cinema/{cinema_id}?date=YYYY-MM-DD` | `fetchShowtimesByCinema` | Live showtimes, then mock fallback on failure |
| GET | `/api/v1/showtimes/by-movie/{movie_id}?date=YYYY-MM-DD` | `fetchShowtimesByMovie` | Live showtimes, then mock fallback on failure |

These paths are evidenced by `src/services/cinemaApi.js:988-1129,1228-1357`; backend route declarations are in `_api_ref/src/app/api/routes/cinemas.py:23`, `movies.py:23`, `showtimes.py:44-118`.

## Backend-declared but not currently consumed by root UI

- `GET /api/v1/room-layouts`, `/room-layouts/resolve`, `/room-layouts/{layout_id}`.
- Admin room asset upload/inspection and public capability-token delivery.
- Admin room mapping CRUD-like actions.
- Seatmap snapshot routes are now included in `_api_ref/src/app/api/router.py` for the delayed sync flow. Quote, booking-request, and admin quote/request route modules still exist but are not included.

## Missing/unsupported frontend contract

`src/services/cinemaApi.js:1763-1766` contains a conditional GET for `/showtimes/{id}/seats`, but it is unreachable in the current configuration because `HAS_REALTIME_SEAT_API = false`. `:1812-1819` contains a conditional POST to `/showtimes/{id}/verify-seats`, also unreachable. The backend route inventory has no matching seat endpoint in `showtimes.py`, so this contract is **NOT IMPLEMENTED/NOT VERIFIED**.

## Response handling

The frontend expects `{ data: { items: [...] } }` or a directly returned object because `requestApiJson` returns `json.data ?? json` (`src/services/cinemaApi.js:412-420`). It tracks endpoint state, maps 502/503/upstream codes separately, times out requests after 12 seconds, and falls back to static data. There is no frontend authentication/session header for catalog calls.

## External CGV integration

The backend adapter signs and calls CGV catalog, movie schedule, cinema schedule, login, and seatmap endpoints (`_api_ref/src/app/integrations/cgv/adapter.py:265-368`). It uses environment-based CGV configuration and bounded request logic. Exact upstream availability, rate limits, and current response compatibility were not verified in this audit.
