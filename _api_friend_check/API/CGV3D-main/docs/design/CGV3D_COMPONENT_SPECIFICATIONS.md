# CGV3D Component Specifications

## Shared shell

### Header

Purpose: brand, journey navigation and assistance entry point. Structure: brand mark/name, primary links, assistance action. States: default, active route, compact mobile menu, disabled prerequisite link. Reuse `AppLayout`; split into visual subcomponents only when implementing.

### Disclaimer banner

Keep `BookingAssistanceDisclaimer`. Style as a low-noise amber/glass notice. It must state that selected seats are preferences, no reservation or payment occurs, and a consultant confirms availability.

## Catalog components

### Movie card / grid

Poster, title, runtime/format metadata, genre badges and one primary action. States: loading skeleton, loaded, selected, unavailable image, error. Desktop uses responsive grid; mobile becomes two-column compact cards or a horizontal rail. Reuse catalog DTOs and current selection handlers.

### Search/filter controls

Controlled search input, genre/format chips and sort select. Keep URL/state synchronization out of the visual primitive. Provide clear button and empty result state.

### Cinema card

Image, cinema name, address and supported formats. Selected state uses red border plus check/label. Do not imply current seat availability.

### Showtime selector

Date pills followed by grouped time buttons. Display room and format metadata. Use disabled only for unavailable data returned by the API, not guessed seat state. Preserve the current showtime DTO and navigation behavior.

## Viewer components

### Viewer toolbar

Desktop: floating top/low-center control bar. Mobile: bottom sheet or horizontal scroll. Contains Overview, Seat Selection, First Person Preview and Reset Camera. Reuse `ViewerToolbar` and `viewerStore` actions.

### Seat legend

Use categories currently supported by the static layout: Standard, VIP and Sweetbox, plus Selected and WebGL/2D fallback indicators. Do not add Sold/Unavailable to the customer UI without a real availability source; if shown as a future visual state, label it as illustrative.

### Selection summary

Sticky desktop side panel; mobile bottom drawer. Show selected labels, category, count, edit/clear and continue. Include the assistance notice. Reuse the current selection summary and confirmation route.

### Feedback components

Loading skeleton/spinner, empty state, error card with retry, WebGL unavailable message and GLB fallback notice. Every error must retain selection where technically possible.

## Form and feedback components

Buttons: primary red, secondary glass, quiet text, destructive only for clear selection. Inputs need labels, error text and focus state. Dialogs trap focus; toasts are non-blocking and also have an accessible live region. Use the existing confirmation/Zalo semantics rather than introducing booking-request terminology.

## Responsive behavior

At <=640px, collapse navigation, move summaries to a drawer, keep seat controls reachable with one hand, and prefer the 2D seat map if WebGL performance or viewport space is inadequate. At >=900px use multi-column layouts and a persistent summary panel.
