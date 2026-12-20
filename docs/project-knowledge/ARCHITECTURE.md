# Architecture

## Runtime architecture

```mermaid
flowchart LR
  Browser[Customer browser] --> React[React App]
  React --> State[App.jsx booking state]
  React --> ApiClient[src/services/cinemaApi.js]
  React --> Viewer[React Three Fiber viewer]
  ApiClient --> ViteProxy[Vite /api proxy]
  ViteProxy --> FastAPI[_api_ref FastAPI]
  FastAPI --> CGV[CGV upstream API]
  FastAPI --> PostgreSQL[(PostgreSQL)]
  React --> Static[Static catalogs and room layouts]
  React --> Zalo[Zalo external handoff]
```

The root browser flow does not directly use most persistence-oriented backend features. The active frontend contract is catalog, showtime, and room-layout behavior; seat data currently comes from local layout generation because realtime seat API is disabled (`src/services/cinemaApi.js:24-27,1729-1761`).

## Layers

1. Presentation: `src/components`, `src/index.css`, Tailwind classes.
2. Orchestration/state: `src/App.jsx`.
3. Frontend service/normalization: `src/services/cinemaApi.js`.
4. Static domain/config: `src/data`, `src/config`, `src/utils`.
5. 3D rendering: `src/components/cinema3d`.
6. Backend HTTP: `_api_ref/src/app/api` and `main.py`.
7. Backend services/repositories/models: `_api_ref/src/app/services`, `repositories`, `db/models`.
8. Integrations/storage/validation: `_api_ref/src/app/integrations`, `storage`, `assets`, `validation`.

## Main dependency relationships

```mermaid
flowchart TD
  App[src/App.jsx] --> Steps[StepMovie / StepCinema / StepShowtime / StepSeat3D / StepConfirmZalo]
  App --> Api[src/services/cinemaApi.js]
  Api --> Catalog[src/data/cgvNationwideData.js]
  Api --> LayoutConfig[src/config/cinemaFormats.js]
  StepSeat[StepSeat3D] --> Scene[CinemaScene]
  Scene --> Room[CinemaRoom]
  Scene --> Seats[SeatGrid]
  Room --> Assets[cinemaAssets.js]
  Seats --> Assets
  Api --> Backend[FastAPI catalog/showtime endpoints]
  Backend --> Adapter[CGVAdapter + CGVNormalizer]
  Backend --> DB[(SQLAlchemy/PostgreSQL for snapshot/quote/admin features)]
```

## Important architectural observations

- `App.jsx` owns the booking state machine and passes callbacks down; there is no router or global state library.
- API responses are normalized at the frontend and backend boundaries, then merged with static metadata.
- The backend advertises a wider snapshot/quote/booking/admin architecture than the customer frontend currently consumes. `api/router.py` registers health, catalog, showtimes, room layouts/assets/mappings only; quote, booking-request, and seatmap-snapshot routers are present but not included there (`_api_ref/src/app/api/router.py:20-27`).
- Vite plugins in `vite.config.js` implement development-only trailer status and CGV image proxy behavior. They are not a production backend replacement.
