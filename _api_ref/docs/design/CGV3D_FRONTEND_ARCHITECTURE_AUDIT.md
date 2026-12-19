# CGV3D Frontend Architecture Audit

## Scope

This audit is based on the repository as inspected on 2026-12-16 and the supplied visual references. Reference imagery is treated as design direction, not as evidence that a feature already exists.

## Verified current architecture

- React 18, TypeScript and Vite.
- A small internal router in `frontend/src/app/router.tsx`; routes are `/`, `/cinemas`, `/movies`, `/showtimes`, `/seats`, `/confirm`, plus the debug viewer route.
- `App.tsx` owns journey-level selected cinema, movie, showtime and screening context.
- `AppLayout` renders the shared header, navigation and service disclaimer.
- Catalog and showtime data are loaded through `useCatalogResources`, `catalogApi` and `showtimesApi`.
- Seat preferences are handled locally by `viewerStore` and `userSeatSelection`; the product does not reserve seats or query live seat availability.
- `StaticSeatSelectionPage` composes 3D/2D modes, summary UI and the direct Zalo handoff flow.
- `ViewerCanvas` composes R3F scene infrastructure, `RoomSceneRoot`, `CameraController`, static seat batches, GLB loading, WebGL detection and fallback states.
- `staticCinemaLayout.ts` is authoritative for static seat coordinates and layout selection. It supports standard, IMAX/large and boutique/VIP layouts.
- Styling is one large CSS file, `frontend/src/styles/index.css`, with semantic class names but no formal token layer or component styling package.
- Tests are in `frontend/tests` and discovered by `tests/**/*.test.{ts,tsx}`.

## Reusable foundations

Reuse the current router, `AppLayout`, catalog DTOs/API hooks, screening context, `viewerStore`, `StaticSeatSelectionPage`, `Seatmap2D`, `ViewerCanvas`, `ViewerToolbar`, `ViewerErrorBoundary`, `BookingAssistanceDisclaimer`, Zalo configuration and existing test fixtures.

## Gaps against the reference direction

- Current visual language is slate/blue/green/amber, while the reference proposes charcoal, glass surfaces, controlled red and cinematic imagery.
- There is no formal design-token contract, typography loading policy, or component library boundary.
- Current page composition is functional card/form UI rather than the proposed marketing-style landing, discovery grid and detail layouts.
- The current viewer heading still describes a procedural graybox; production GLB and production seat assets are not yet equivalent to the references.
- The current product has no verified real-time availability and must not display sold/held semantics as facts.
- Responsive CSS exists in the stylesheet, but there is no evidence of a complete mobile interaction specification for all pages.

## Recommended architecture direction

Keep the current feature folders and add a thin shared UI layer:

```text
app/
  App.tsx, router.tsx, providers/
components/
  layout/, common/
design-system/
  tokens.css, primitives/, feedback/
features/
  catalog/, showtimes/, viewer/, booking/, zalo/
```

The design-system layer should own visual primitives only. Feature components should own domain behavior. `App.tsx` should remain the journey coordinator until route/state complexity justifies a router migration.

## State boundaries

- Server state: catalog and showtime API hooks.
- Journey state: selected cinema/movie/showtime/screening in `App`.
- Viewer state: camera, selection, hover and performance state in `viewerStore`.
- Presentation state: dialogs, drawers and toasts local to the owning feature.
- Never place live availability, payment or reservation state in the viewer store unless product scope changes explicitly.

## Risks

1. A visual rewrite can accidentally alter the tested customer flow.
2. A shared token migration can cause broad CSS regressions because selectors currently live in one file.
3. A marketing homepage may imply booking guarantees; disclaimer language must remain visible.
4. Viewer overlays must not steal pointer events from seat picking or reduce mobile fallback accessibility.
5. Multiple Three.js instances remain a test warning and should be resolved separately from the visual redesign.
