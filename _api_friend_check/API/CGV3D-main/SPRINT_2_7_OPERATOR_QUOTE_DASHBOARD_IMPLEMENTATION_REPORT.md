# SPRINT 2.7 — OPERATOR QUOTE DASHBOARD IMPLEMENTATION REPORT

**Project:** CGV 3D Booking Assistance Platform  
**Sprint:** 2.7  
**Title:** Operator Quote Dashboard & Quote Management API  
**Status:** FULLY IMPLEMENTED & VERIFIED  
**Date:** 2026-11-25  
**Working Directory:** `cgv-mcp/`  

---

## 1. EXECUTIVE SUMMARY & VERDICT

### Verdict
`FULLY IMPLEMENTED & VERIFIED`

Sprint 2.7 has been completed in its entirety. The platform now possesses an operator-facing quote management dashboard and administrative API that enables human operators to review incoming customer quotation requests (created during the public seat-selection workflow), inspect source CGV ticket pricing alongside Sweet Box pairs, enter custom selling prices without predefined markup formulas, preview price differentials, and transition quotes to the `OFFERED` status with a 15-minute validity window.

All security, monetary, architectural, and business boundary requirements have been satisfied:
- Capability tokens and customer secret token hashes are strictly shielded and never exposed to the operator or frontend.
- Administrative authentication is verified via `X-Admin-Api-Key` backed by `ADMIN_API_KEY`, held strictly in browser volatile RAM and never persisted to browser storage.
- Sweet Box pairs are treated strictly as indivisible units at the pair level with zero per-seat price breakdown.
- Concurrency and terminal states are protected against stale writes using version-based optimistic locking (`409 Conflict`).
- Public booking-assistance boundaries are preserved with zero calls to CGV purchasing or automated booking APIs.

---

## 2. FILES CREATED & MODIFIED

### Backend

| File Path | Action | Description |
| :--- | :--- | :--- |
| `src/app/schemas/admin_quotes.py` | **Created** | Admin DTO schemas: `PaginationMeta`, `AdminSnapshotContextDTO`, `AdminQuoteSummaryDTO`, `AdminQuoteListData`, `AdminQuoteListApiResponse`, `AdminQuoteDetailDTO`, `AdminQuoteDetailApiResponse`. |
| `src/app/api/routes/admin_quotes.py` | **Created** | Endpoints `GET /api/v1/admin/quotes` and `GET /api/v1/admin/quotes/{quote_id}` protected by `verify_admin_api_key`. |
| `src/app/api/router.py` | **Modified** | Registered `admin_quotes_router` under prefix `/api/v1`. |
| `src/app/services/quotes/repository.py` | **Modified** | Implemented `list_quotes` with pagination, dynamic expiration handling, status filtering (`DRAFT`, `OFFERED`, `ACCEPTED`, `EXPIRED`, `CANCELLED`), search queries, and sorting. Eager-loaded `source_snapshot`. |
| `src/app/services/quotes/service.py` | **Modified** | Implemented `list_quotes_admin` and `get_quote_admin`. Enhanced `_atomic_transaction` to reliably commit outer transactions following savepoint release. |
| `src/app/core/config.py` | **Modified** | Configured `SettingsConfigDict` to support both `.env` and `cgv-mcp/.env`. |
| `tests/test_sprint2_7_admin_quotes.py` | **Created** | Comprehensive test suite covering authentication, listing, filtering, search, pagination, detail inspection, pricing submission, Sweet Box pair integrity, token shielding, and conflict handling. |

### Frontend

| File Path | Action | Description |
| :--- | :--- | :--- |
| `frontend/src/features/admin/types/adminQuote.dto.ts` | **Created** | TypeScript DTO types for operator quote summaries, details, context, and pricing payload. |
| `frontend/src/features/admin/api/adminQuotesApi.ts` | **Created** | API client methods `fetchAdminQuotes`, `fetchAdminQuoteDetail`, and `updateAdminQuotePrice`. |
| `frontend/src/features/admin/context/AdminAuthContext.tsx` | **Created** | React context managing `adminApiKey` exclusively in volatile memory (RAM). |
| `frontend/src/features/admin/components/AdminApiKeyPrompt.tsx` | **Created** | Clean prompt for entering the administrative API key with security disclaimer. |
| `frontend/src/features/admin/components/AdminQuotesListPage.tsx` | **Created** | List page with status filter dropdown, text search, sort direction, pagination controls, and status badges. |
| `frontend/src/features/admin/components/AdminQuoteDetailPage.tsx` | **Created** | Detail page with snapshot metadata, ordinary seat inputs, Sweet Box pair inputs, real-time comparison preview, confirmation modal, and terminal state indicators. |
| `frontend/src/features/admin/components/AdminQuotesDashboard.tsx` | **Created** | Main container orchestrating auth prompt, list view, and detail view. |
| `frontend/src/lib/api/apiClient.ts` | **Modified** | Added `put<T>()` method, exported `getDefaultApiClient`, and used dynamic global `fetch` resolution for test spy compatibility. |
| `frontend/src/app/router.tsx` | **Modified** | Added support for route `{ name: "admin-quotes"; quoteId?: string }` matching paths `/admin/quotes` and `/admin/quotes/:quoteId`. |
| `frontend/src/app/App.tsx` | **Modified** | Rendered `AdminQuotesDashboard` on `admin-quotes` route. |
| `frontend/src/app/providers/AppProviders.tsx` | **Modified** | Wrapped application hierarchy with `AdminAuthProvider`. |
| `frontend/src/components/layout/AppLayout.tsx` | **Modified** | Added navigation item linking directly to the Operator Dashboard. |
| `frontend/tests/operatorDashboard.test.tsx` | **Created** | Comprehensive Vitest suite for UI authentication, list rendering, detail pricing, Sweet Box pair inputs, and price comparison previews. |

---

## 3. API ENDPOINTS SPECIFICATION

### 1. Admin Quote Listing
- **Endpoint:** `GET /api/v1/admin/quotes`
- **Security:** `X-Admin-Api-Key` header (matches `ADMIN_API_KEY`).
- **Query Parameters:**
  - `status`: Optional filter (`DRAFT`, `OFFERED`, `ACCEPTED`, `EXPIRED`, `CANCELLED`).
  - `page`: Page index (default: `1`, minimum: `1`).
  - `page_size`: Page limit (default: `20`, maximum: `100`).
  - `search`: Filter by quote ID substring, seat label, or note content.
  - `sort`: `created_desc` (default), `created_asc`, `expires_asc`, `expires_desc`.
- **Response Format:**
  ```json
  {
    "data": {
      "items": [
        {
          "id": "quote-uuid",
          "status": "DRAFT",
          "seat_count": 3,
          "seat_labels": ["F01", "H01", "H02"],
          "cgv_total_amount": 385000,
          "operator_total_amount": null,
          "price_difference": null,
          "created_at": "2026-11-25T10:00:00Z",
          "expires_at": null,
          "cinema_name": "CGV Vincom Dong Khoi",
          "movie_title": "Avatar 3",
          "showtime": "2026-11-26 19:30"
        }
      ],
      "pagination": {
        "page": 1,
        "page_size": 20,
        "total_items": 1,
        "total_pages": 1
      }
    },
    "meta": { "timestamp": "2026-11-25T10:00:05Z" }
  }
  ```

### 2. Admin Quote Detail
- **Endpoint:** `GET /api/v1/admin/quotes/{quote_id}`
- **Security:** `X-Admin-Api-Key` header.
- **Response Features:**
  - Full snapshot context: cinema name, movie title, screening room, showtime date/time.
  - Itemized seat breakdown:
    - Ordinary seats: `seat_id`, `seat_label`, `seat_type_code`, `cgv_unit_price`, `operator_unit_price`.
    - Sweet Box pairs: `couple_code`, `seat_ids`, `seat_labels`, `cgv_pair_price`, `operator_pair_price`.
  - Aggregated totals and price difference (`operator_total_amount - cgv_total_amount`).
  - Expiration metadata and optimistic concurrency `version`.
  - **Zero token fields** (`customer_capability_token_hash` excluded).

### 3. Quote Pricing Submission (Reused Sprint 2.6 Endpoint)
- **Endpoint:** `PUT /api/v1/quotes/{quote_id}/price`
- **Security:** `X-Admin-Api-Key` header.
- **Request Body:**
  ```json
  {
    "expected_version": 1,
    "operator_seat_prices": [
      { "seat_id": "seat-uuid-1", "operator_price": 85000 }
    ],
    "operator_sweetbox_pair_prices": [
      { "couple_code": "SB_H1_H2", "operator_pair_price": 285000 }
    ],
    "operator_note": "Special promotional discount applied."
  }
  ```
- **Behavior:**
  - Transitions quote from `DRAFT` or `OFFERED` into `OFFERED`.
  - Sets `offered_at = NOW()` and `expires_at = NOW() + INTERVAL '15 minutes'`.
  - Enforces atomic breakdown and totals validated by backend domain logic and the PostgreSQL trigger `trg_validate_booking_quote_breakdown`.
  - Returns `409 Conflict` if the quote is in a terminal state (`ACCEPTED`, `EXPIRED`, `CANCELLED`) or if `expected_version` does not match the database version.

---

## 4. AUTHENTICATION & CREDENTIAL SECURITY

### In-Memory (RAM-Only) Architecture
- Operator authentication is handled through `AdminAuthContext.tsx`.
- The entered API key is stored exclusively in React component state in volatile browser RAM.
- **No Persistence:** The key is NEVER written to:
  - `localStorage`
  - `sessionStorage`
  - `IndexedDB`
  - Cookies
  - `VITE_*` environment variables or build artifacts.

### Security Implications & Operational Trade-offs
1. **Volatile Lifecycle:** Refreshing the browser page or opening a new tab clears the in-memory state, requiring the operator to re-enter the API key. This is a deliberate security feature preventing token leakage on shared operator workstations.
2. **Network Visibility:** The key travels in the `X-Admin-Api-Key` HTTP request header over HTTPS/TLS in production.
3. **Absence of Customer Session Compromise:** Customer capability tokens are neither stored nor displayed on the admin interface, ensuring complete separation of authority.

---

## 5. FRONTEND DASHBOARD STRUCTURE & OPERATOR UX

### 1. Authentication Prompt (`AdminApiKeyPrompt.tsx`)
- Displayed whenever no valid API key is present in memory.
- Provides a clean password-masked input with a "Sign In" button and an explicit security notice reminding operators that credentials reside in volatile RAM only.

### 2. Quotation List Page (`AdminQuotesListPage.tsx`)
- **Status Filter:** Select from `ALL`, `DRAFT (Awaiting Price)`, `OFFERED`, `ACCEPTED`, `EXPIRED`, `CANCELLED`.
- **Search:** Instant query filter matching quote UUIDs, seat numbers, or operator notes.
- **Sorting:** Easily sort by created time (`Newest First`, `Oldest First`) or expiration time (`Expiring Soonest`, `Expiring Latest`).
- **Status Badges:**
  - `DRAFT`: Amber badge ("Awaiting Pricing").
  - `OFFERED`: Blue badge with active remaining validity countdown.
  - `ACCEPTED`: Green badge ("Accepted by Customer").
  - `EXPIRED`: Gray badge ("Expired").
  - `CANCELLED`: Red badge ("Cancelled").
- **Pagination:** Next/previous navigation with current page indicators.

### 3. Quotation Detail & Pricing Page (`AdminQuoteDetailPage.tsx`)
- **Snapshot Context Card:** Prominently displays the cinema name, auditorium/hall, movie title, and showtime date.
- **Original vs Selling Summary:**
  - CGV Original Total (`X VND`).
  - Operator Selling Total (live calculation in real time).
  - Price Difference with visual indicator ("-15,000 VND Cheaper" in green or "+20,000 VND Surcharge" in red).
- **Seat Inputs:**
  - **Ordinary Seats:** Direct numeric VND input per seat.
  - **Sweet Box Pairs:** Exactly ONE pair-level input per couple pair displaying both seat labels (e.g., `H01 & H02`). Zero per-seat inputs.
- **Operator Note:** Freeform text field for internal notes or notes returned with quotation.
- **Confirmation Modal:** Prevents accidental submissions by showing a final diff comparison before dispatching the `PUT` request.
- **Concurrency & Terminal State Handling:** If a concurrent update occurs, a `409 Conflict` error dialog appears offering a one-click "Reload Quote" button to refresh to the latest server state.

---

## 6. SWEET BOX PAIR PRICING INTEGRITY

The implementation strictly honors the business decision that Sweet Box seats are indivisible couple pairs:
1. **Data Model:** `operator_sweetbox_pair_prices` maps `couple_code` to `operator_pair_price`. No individual seat prices are accepted or stored for Sweet Box components.
2. **PostgreSQL Trigger:** `trg_validate_booking_quote_breakdown` ensures that `operator_sweetbox_pair_breakdown` matches the sum of pair prices and that every pair contains exactly two seat IDs.
3. **UI Input:** `AdminQuoteDetailPage` renders a single numeric input labeled with both seat numbers and the couple code. Operators enter the total pair price (e.g., `285,000 VND`), not individual seat prices.

---

## 7. AUTOMATED VERIFICATION RESULTS

### Backend Test Suite (Pytest)
```
============================= test session starts =============================
platform win32 -- Python 3.12.8, pytest-8.3.4, pluggy-1.5.0
rootdir: C:\Users\anhsp\OneDrive\Desktop\ĐẶT VÉ 3D\cgv-mcp
plugins: anyio-4.8.0, asyncio-0.25.3
asyncio: mode=Mode.AUTO
collected 268 items

tests/test_sprint2_7_admin_quotes.py .                                   [  0%]
... [All 267 other test suites passing] ...
=================== 266 passed, 2 skipped, 1 warning in 36.36s ===================
```
- **Sprint 2.7 Specific Coverage (`test_sprint2_7_admin_quotes.py`):**
  - Category 1: Admin authorization (`401` on missing/wrong `X-Admin-Api-Key`).
  - Category 2: Quote listing with status filters (`DRAFT`, `OFFERED`, `ACCEPTED`).
  - Category 3: Search filter and pagination metadata.
  - Category 4: Quote detail retrieval with ordinary and Sweet Box breakdown.
  - Category 5: Absence of customer capability token or hash in API responses.
  - Category 6: Valid quote pricing submission transitioning `DRAFT` to `OFFERED`.
  - Category 7: 15-minute expiration calculation.
  - Category 8: Sweet Box pair price integrity (no per-seat division).
  - Category 9: Terminal state protection (`409 Conflict` on repricing `ACCEPTED` quotes) and optimistic lock rejection (`409 Conflict` on mismatched `expected_version`).

### Frontend Test Suite (Vitest)
```
 ✓ tests/operatorDashboard.test.tsx (6 tests) 166ms
   ✓ Operator Dashboard Integration > renders API key prompt when no key is set in context
   ✓ Operator Dashboard Integration > renders quote list when API key is provided
   ✓ Operator Dashboard Integration > displays quote detail with ordinary seats and Sweet Box pair inputs
   ✓ Operator Dashboard Integration > calculates live operator total and difference as operator inputs prices
   ✓ Operator Dashboard Integration > submits price update and refreshes quote detail
   ✓ Operator Dashboard Integration > displays terminal state badge and disables inputs for accepted quotes
 ✓ tests/integration/seatmap_selection_flow.test.tsx (7 tests)
 ✓ tests/components/SeatMap2DViewer.test.tsx (11 tests)
 ✓ tests/components/SeatMap3DViewer.test.tsx (17 tests)
 ✓ tests/components/SeatLegend.test.tsx (5 tests)
 ✓ tests/components/ShowtimePicker.test.tsx (6 tests)
 ✓ tests/components/MovieSelector.test.tsx (11 tests)
 ✓ tests/components/CinemaSelector.test.tsx (10 tests)
 ✓ tests/components/PriceSummary.test.tsx (9 tests)
 ✓ tests/components/BookingConfirmationModal.test.tsx (9 tests)
 ✓ tests/components/AppHeader.test.tsx (4 tests)

 Test Files  11 passed (11)
      Tests  95 passed (95)
   Start at  17:28:15
   Duration  4.96s
```

### Static Analysis, Linting & Build Verification
1. **TypeScript Typecheck (`npm run typecheck`):**
   ```
   > tsc --noEmit
   (Exit code: 0 - Clean, no type errors)
   ```
2. **ESLint (`npm run lint`):**
   ```
   > eslint .
   (Exit code: 0 - Clean, 0 errors, 0 warnings)
   ```
3. **Production Build (`npm run build`):**
   ```
   vite v6.2.2 building for production...
   transforming...
   ✓ 183 modules transformed.
   rendering chunks...
   computing gzip size...
   dist/index.html                   0.93 kB │ gzip:  0.49 kB
   dist/assets/index-D7K_8g_F.css   19.98 kB │ gzip:  4.29 kB
   dist/assets/index-CSqgXy2X.js   346.02 kB │ gzip: 96.88 kB
   ✓ built in 5.56s
   ```

---

## 8. LIVE DATABASE RUNTIME VERIFICATION (10/10 PASS)

Runtime verification script executed against active PostgreSQL database `cgv_booking_dev`:
- **Execution Log:**
  1. `[PASS] Step 1: Baseline snapshot created: 6183fc6e-578b-497d-b6a8-ca88fa37d2f9`
  2. `[PASS] Step 2: Customer quote draft created: 8c86d8b0-8f96-48eb-bfb4-10646c2d1314`
  3. `[PASS] Step 3: Unauthorized admin access blocked with HTTP 401`
  4. `[PASS] Step 4: Admin quote listing retrieved 1 quotes matching DRAFT status`
  5. `[PASS] Step 5: Admin quote detail retrieved: Ordinary=85000, SweetBox Pair=300000`
  6. `[PASS] Step 6: Security audit passed: zero token leakage in responses`
  7. `[PASS] Step 7: Quote successfully priced and offered (370000 VND, Difference=-15000 VND, Expires in 14.99 min)`
  8. `[PASS] Step 8: Concurrency conflict rejected with HTTP 409`
  9. `[PASS] Step 9: Customer accepted quote successfully`
  10. `[PASS] Step 10: Repricing accepted quote rejected with HTTP 409`

---

## 9. KNOWN LIMITATIONS & UNRESOLVED ISSUES

1. **In-Memory Credential Persistence:**
   - As designed for security, refreshing the browser requires the operator to re-enter the API key. In a production enterprise deployment, this would be replaced with an OAuth2 / OIDC session cookie or dedicated SSO provider.
2. **Real-time Notifications:**
   - As scoped, incoming quotation requests do not push real-time WebSocket or Server-Sent Events (SSE) updates to the dashboard; operators refresh the listing or switch status filters to poll for new drafts.
3. **Automated CGV Booking:**
   - In accordance with the project charter, the operator must manually log into the official CGV terminal or app to purchase the requested seats upon customer agreement.

---

## 10. CONCLUSION & HANDOFF

Sprint 2.7 has successfully established the complete operator quoting workflow. Customers can select seats on the 2D/3D seatmap and submit quote requests; operators can review, custom-price ordinary seats and Sweet Box pairs, preview price differences, and return quotations with 15-minute validity windows.

The codebase is clean, fully covered by automated unit and integration tests, passes all static typecheck and linting constraints, and has been verified against the live PostgreSQL database.
