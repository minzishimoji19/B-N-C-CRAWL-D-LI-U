# Frontend Guide

## Application structure

`src/main.jsx` mounts one `App` under `React.StrictMode`. There is no client-side router. `App.jsx` conditionally renders one step component at a time and scrolls the booking section after transitions.

## Routes/pages

There are no URL routes or separate pages. The single-page experience has: header/hero, booking stepper, movie/cinema selection, showtime selection, 3D seat selection, confirmation/Zalo, and footer.

## State management

All state is local React state in `App.jsx`: booking mode, current/max step, selected entities, date/showtime, seat layout, seats/POV/view mode, combos/note, API status, and loading/retry state. Derived collections use `useMemo`; live fetch effects use `useEffect` with cancellation flags. There is no Redux, Zustand, context, or persisted browser state.

## 3D architecture

`StepSeat3D` delegates rendering to `CinemaScene`. `CinemaScene` owns the R3F `Canvas`, lighting/postprocessing/error boundary, camera controller, `CinemaRoom`, and `SeatGrid`. `CinemaRoom` builds the room, screen, walls, carpet, signage, and assets. `SeatGrid` renders rows, clickable seats, labels, Sweetbox booths, and GLB instances. `cinemaAssets.js` creates procedural textures/geometries.

## UX states

Loading and error handling are present for API status, seat loading, image fallback, and 3D error boundary. Empty data generally falls back to static catalog/showtimes. The API badge is hidden when API is live and explains fallback/upstream states otherwise. The UI is responsive through Tailwind breakpoints, but no automated responsive/browser test is present.

## Reuse and maintainability observations

- Shared shell and step components are reasonably separated.
- `App.jsx` and `cinemaApi.js` are large orchestration modules (684 and 1,849 lines) and hold many responsibilities.
- `CinemaRoom.jsx` and `SeatGrid.jsx` are large rendering modules (1,649 and 1,184 lines), mixing scene construction, geometry/material details, and interaction support.
- Catalog fallback and normalization rules are duplicated across static data and API mapping paths; this is a technical-debt risk, not a verified defect.
