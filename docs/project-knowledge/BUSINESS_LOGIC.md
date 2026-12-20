# Business Logic

## Booking journey

```mermaid
sequenceDiagram
  actor User
  participant UI as App.jsx + steps
  participant API as cinemaApi.js
  participant Backend as FastAPI
  participant CGV as CGV upstream
  participant Viewer as 3D viewer
  participant Zalo as Zalo

  User->>UI: Choose movie or cinema
  UI->>API: Load catalog/showtimes
  API->>Backend: GET catalog/showtimes
  Backend->>CGV: Fetch and normalize
  Backend-->>API: Normalized response
  API-->>UI: Filter 2D and map metadata
  User->>UI: Choose cinema/movie/date/showtime
  UI->>API: Resolve local room layout
  API-->>Viewer: Static seat positions and prices
  User->>Viewer: Select seats / POV
  User->>UI: Add combos and note
  UI->>API: verifySeatsAvailability (currently short-circuited)
  UI->>Zalo: Copy order text and open partner URL
```

## Rules evidenced in code

- Default booking mode is `by_movie`; changing mode clears all downstream selections (`src/App.jsx:55-83,250-276`).
- A movie-first flow selects movie → cinema → showtime → seat viewer → confirmation. Cinema-first reverses the first two selections.
- Showtimes are filtered to standard 2D; excluded formats include 3D, IMAX, 4DX, SCREENX, premium formats, etc. Sweetbox is explicitly retained (`src/services/cinemaApi.js:34-67`). Early/sneak/special showtimes are excluded when flagged or before release date (`:487-610`).
- Live catalog data is preferred; static catalog is a fallback. If live showtimes succeed but match to zero, the code intentionally returns an empty result rather than replacing it with mock data in one path (`:1370-1391`).
- Room selection prefers `public/data/real_room_layouts.json`, then standard mock layout (`src/services/cinemaApi.js:1724-1732`).
- Seat pricing is derived locally from time of day and seat type. Sweetbox is priced as a pair and VIP receives a surcharge (`:1733-1749`).
- Confirmation formats a KTEA message with movie, cinema, date/time/room/format, seats, combos, total and note (`src/components/StepConfirmZalo.jsx:118-153`).

## State and edge cases

`App.jsx` cancels stale showtime effects, resets dependent state when navigating backward, and removes selected seats no longer available after a seat-map refresh. This is good defensive UI behavior. However, because realtime availability is disabled, the currently displayed availability is synthetic and every selected seat is treated as available before Zalo handoff.

## Not implemented in customer flow

There is no payment, ticket issuance, hold reservation, or authenticated CGV booking transaction. “Chốt vé” means copying a request and handing off to KTEA on Zalo. Backend quote/booking state machines exist in `_api_ref` but are not connected to this UI.
