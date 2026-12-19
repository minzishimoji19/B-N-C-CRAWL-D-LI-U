# CGV3D Page Specifications

The following describes the target visual experience while preserving the verified product flow: Cinema → Movie → Showtime → static seat preferences → review/contact → Zalo.

## 1. Homepage / cinema landing

Hero: concise value proposition, cinematic image/ambient background, “Explore movies” and assistance action. Below: current cinemas or featured movies and a four-step explanation. Data: catalog APIs. Loading: hero skeleton and card skeletons. Error: retryable catalog state. Mobile: hero becomes stacked and action remains above the fold.

## 2. Movie discovery

Header, search/filter row, responsive movie grid and selected-cinema context. Primary interaction is choosing a movie; no seat availability claim. Empty and loading states must be explicit.

## 3. Movie detail

Poster/hero, title, duration, formats, synopsis and cinema/showtime entry point. Ambiguity: supplied images show trailer preview and selected cinema panel, but the current DTO contract does not prove trailer URLs or rich cast data. Implement those only after contract confirmation.

## 4. Cinema and showtime selection

Cinema cards followed by date pills and time groups. Keep the current route prerequisites and selected context. A selected showtime leads to static layout resolution; it does not call a live seatmap.

## 5. Auditorium entrance

Transition card explaining the 3D/2D choice, room/movie/showtime context and the assistance disclaimer. The “Enter 3D Auditorium” action should navigate to the existing seats route, not imply a purchase.

## 6. 3D auditorium / seat selection

Full-width viewer with contextual header, floating camera controls, seat legend and selected-seat summary. `ViewerCanvas`, `RoomSceneRoot`, `GlbRoom`, static seat batches, `CameraController` and the 2D map remain the implementation foundation. Layout and coordinates continue to come from `staticCinemaLayout.ts`.

## 7. Seat review

Show movie, cinema, room, time and selected preferred seats. Provide edit and continue-to-contact actions. State must survive back navigation.

## 8. Contact information

Collect only the information required for consultant handoff and clearly label it as an assistance request. Confirm consent and show the no-reservation/no-payment notice. Exact persistence behavior is not inferred from the images; use the existing Zalo flow and approved backend contract.

## 9. Confirmation and Zalo handoff

Success state summarizes preferences and provides the configured Zalo action plus copy-summary/return actions. Do not claim an official CGV booking reference or guaranteed seat hold.

## 10. System states

Loading auditorium, WebGL unavailable, GLB failure, no showtimes, API error and empty search results each need a distinct message and recovery action. Preserve selected preference state across renderer fallback and retry.

## Ambiguities to resolve before implementation

- Whether a real logo asset exists and its usage rights.
- Whether movie posters, cinema photos and trailer URLs are available from current APIs.
- Whether contact information is sent directly to Zalo or only encoded into a user-initiated deep link.
- Whether “VIP”, “Sweetbox” and “3D” are catalog metadata or purely visual categories for each layout.
- Whether the reference’s “sold/unavailable” state is intentionally illustrative; it conflicts with the current no-realtime-availability product boundary.
