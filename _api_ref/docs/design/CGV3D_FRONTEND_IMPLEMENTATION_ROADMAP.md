# CGV3D Frontend Implementation Roadmap

This is a proposal only. No implementation is included in this phase.

## Phase A — foundations

Files likely to change: new `design-system/` token/primitives files and incremental additions to `styles/index.css`; `AppLayout` only for composition. Establish tokens, typography, focus, button/input/card primitives and responsive containers.

Dependencies: approved fonts/assets. Risks: broad CSS regressions. Acceptance: existing routes render with unchanged behavior and no accessibility contrast regressions. Tests: visual smoke, existing full frontend suite, keyboard focus checks.

## Phase B — shared catalog components

Files: catalog components, shared cards, filters, loading/empty/error states. Reuse `catalog.dto.ts`, `catalogApi.ts` and existing hooks. Acceptance: cinema/movie selection and retry behavior remain intact; no API contract changes. Tests: selection, empty, loading and error states.

## Phase C — homepage, discovery and detail presentation

Files: `App.tsx`, catalog pages, new detail composition, shared layout. Dependencies: confirmed poster/cinema/trailer fields. Risks: inventing unsupported data. Acceptance: reference-inspired hierarchy without claiming unavailable metadata. Tests: route transitions and responsive snapshots/manual checks.

## Phase D — cinema/showtime and auditorium entry

Files: cinema/showtime pages, stepper/header components. Reuse current DTOs and route prerequisites. Acceptance: Cinema → Movie → Showtime remains deterministic and leads to the existing static layout. Tests: selection prerequisite and back-navigation tests.

## Phase E — viewer chrome and seat selection UI

Files: `ViewerToolbar`, `StaticSeatSelectionPage`, `Seatmap2D`, viewer styles and new legend/summary primitives. Do not alter `staticCinemaLayout.ts`, seat coordinates or `viewerStore` semantics. Acceptance: 3D/2D selection, camera controls and preference disclaimer work at desktop/mobile. Tests: existing viewer/seat suites plus keyboard 2D interaction.

## Phase F — GLB and asset presentation

Files: viewer scene UI only after runtime proof; production GLB/seat asset work is separate from customer UI. Dependencies: published asset contract and browser evidence. Acceptance: GLB/fallback lifecycle preserves selection and coordinate contract. Tests: browser network/console evidence, asset replacement, fallback and performance budget.

## Phase G — review, contact and confirmation

Files: booking confirmation components, contact presentation and Zalo handoff UI. Reuse current Zalo configuration and product disclaimer. Acceptance: selected preferences are summarized accurately and user initiates contact; no reservation/payment language. Tests: complete customer journey and invalid/missing data states.

## Phase H — responsive hardening

Files: styles and shared components across all pages. Acceptance: 360px, 640px, tablet and desktop layouts remain usable; 2D fallback is reachable. Tests: browser viewport matrix, keyboard and reduced-motion checks.

## Cross-phase guardrails

- No backend schema or migration changes for visual work.
- No dependency upgrades without a separate compatibility decision.
- No restoration of deleted legacy booking/operator flows.
- Preserve the direct Zalo assistance model and disclaimer.
- Run `npm test -- --run` from `frontend`; tests live under `frontend/tests`.
- Treat screenshots as acceptance references, not as a reason to hard-code one viewport.
