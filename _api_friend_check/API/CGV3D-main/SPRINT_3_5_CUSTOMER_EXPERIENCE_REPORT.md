# SPRINT 3.5 — CUSTOMER BOOKING EXPERIENCE IMPLEMENTATION REPORT

**Project:** CGV 3D Booking Assistance Platform  
**Sprint:** 3.5  
**Phase:** Customer-facing Booking Workflow  
**Type:** Frontend Implementation & API Integration  
**Status:** COMPLETE & VERIFIED

---

## 1. EXECUTIVE SUMMARY

Sprint 3.5 delivers the complete end-to-end customer booking journey on the CGV 3D Booking Assistance Platform. Following the backend domain foundations established in Sprint 2.6 (`BookingQuote`), Sprint 3.1 (Booking Request Domain & Contracts), Sprint 3.3 (Backend REST APIs), and Sprint 3.4/3.4.1 (Operator Dashboard), this sprint introduces a seamless, transparent, and secure customer experience.

Customers can:
1. Browse movies, cinemas, and showtimes with rich poster metadata and format badges.
2. Inspect real-time CGV seat layouts using the interactive 2D seat map and procedural 3D WebGL auditorium viewer.
3. Select seats (including Sweet Box couple-seat pairs) and request an operator price quotation.
4. Review the operator quotation with itemized seat breakdowns, comparing the original CGV ticket price with the platform selling price (`CHEAPER`, `EQUAL`, or `MORE_EXPENSIVE`).
5. Fill out contact details and submit an atomic booking assistance request.
6. Receive a private tracking link backed by a capability token (`customer_access_secret`).
7. Track live request progress across all canonical lifecycle states (`PENDING_REVIEW`, `UNDER_VERIFICATION`, `AVAILABILITY_CONFIRMED`, `AWAITING_CUSTOMER_PAYMENT`, `FULFILLED`, `CANCELLED_CUSTOMER`, `REJECTED_OPERATOR`).
8. View structured bank transfer payment instructions when availability is verified.
9. Inspect finalized fulfillment details, including the official CGV booking reference and ticket dispatch evidence.
10. Cancel requests prior to payment confirmation in compliance with state machine rules.

---

## 2. ARCHITECTURE & COMPONENT BREAKDOWN

### 2.1 Component Tree & File Map
```
cgv-mcp/frontend/src/
├── features/booking/
│   ├── types/
│   │   └── customerBooking.dto.ts               # Complete TypeScript interfaces for Quote & Booking Request
│   ├── api/
│   │   └── customerBookingApi.ts                # API client with token header injection (X-Quote-Token, X-Booking-Request-Token)
│   └── components/
│       ├── CustomerQuoteReviewPage.tsx          # DRAFT waiting screen, OFFERED comparison, and contact form
│       └── CustomerBookingTrackingPage.tsx      # Real-time tracking stepper, payment instructions, fulfillment card
├── features/viewer/
│   └── components/
│       └── SnapshotViewerPage.tsx               # Integrated 'Yêu cầu báo giá' CTA bar in seatmap
├── app/
│   ├── router.tsx                               # Routes: /quotes/:quoteId & /booking-requests/:requestId
│   └── App.tsx                                  # Route switching, secret extraction & state passing
└── lib/utils/
    └── dateUtils.ts                             # formatUtcToVietnamDateTime utility
```

### 2.2 Security Architecture & Token Hygiene
- **Capability-Based Access:** All customer read/cancel actions are authorized via Bearer capability tokens (`X-Quote-Token` for quotes, `X-Booking-Request-Token` for booking requests).
- **Zero LocalStorage Persistence:** In accordance with security requirements, raw access secrets are **never** persisted in `localStorage`. Secrets are retrieved from the URL hash (`#secret=...`), stored in transient React memory, and cached temporarily in `sessionStorage` strictly to survive manual page reloads within the same browser tab.
- **Cardholder Data Protection (PCI-DSS Scoped):** The customer contact form and tracking UI explicitly disallow and validate against payment card numbers (PANs) and CVVs using client-side regex and Luhn checks. Payment is strictly manual bank transfer.
- **Transparent Service Disclaimers:** Prominent banners inform customers that the platform is an independent booking assistance service and not an official CGV ticketing portal. Submitting a request does **not** lock or reserve seats until manual verification is complete.

---

## 3. CUSTOMER JOURNEY PHASES

### Phase A: Catalog & Showtime Exploration
- Customers browse cinema locations and movie listings.
- Selecting a showtime fetches seat inventory and initializes the 2D/3D seat viewer.

### Phase B: Seat Selection & Quote Request
- Customer selects available seats in the 2D SVG seatmap or 3D viewer.
- Sweet Box seats strictly enforce atomic pair selection.
- Clicking the **"Yêu cầu báo giá (X ghế)"** button invokes `POST /api/v1/quotes` with `source_snapshot_id` and selected seat IDs.
- On success, the customer is navigated to `/quotes/:quoteId#secret=...`.

### Phase C: Quote Review & Waiting Screen
- **DRAFT State:** When newly submitted, a pulse animation waiting card is displayed with automatic polling every 3.5 seconds. Customers can cancel the quote if they change their mind.
- **OFFERED State:** Once an operator prices the quote, the screen displays:
  - Original CGV total vs. Operator selling total.
  - Price comparison badge (`Rẻ hơn Xđ`, `Giá gốc`, or `Cao hơn Xđ`).
  - Quote expiration countdown.
  - Operator public notes (e.g., special offers or seat notes).
  - Itemized breakdown table detailing each seat's price.

### Phase D: Contact Form & Booking Request Submission
- Under the price summary, the customer fills in:
  - Full Name (required, min 2 chars).
  - Phone Number (required, Vietnamese format `09...` or `+84...`).
  - Email (optional).
  - Notes for operator (optional).
- On submission, `POST /api/v1/booking-requests` is executed with:
  - `X-Quote-Token: <quote_secret>`
  - `Idempotency-Key: <unique_client_generated_key>`
  - `expected_quote_version_id: <quote_version>`
- The backend atomically transitions the quote to `ACCEPTED` and creates a `BookingRequest` in `PENDING_REVIEW` state.
- Customer is redirected to `/booking-requests/:requestId#secret=...`.

### Phase E: Live Booking Request Tracking
- **Interactive Stepper:** Visual 5-step progress indicator:
  1. Tiếp nhận (`PENDING_REVIEW`)
  2. Kiểm tra ghế CGV (`UNDER_VERIFICATION`)
  3. Ghế khả dụng (`AVAILABILITY_CONFIRMED`)
  4. Chờ thanh toán (`AWAITING_CUSTOMER_PAYMENT`)
  5. Đã xuất vé (`FULFILLED`)
- **Live Polling:** The page auto-polls every 4 seconds while the request is in an active non-terminal state.
- **Payment Instructions Panel (`AWAITING_CUSTOMER_PAYMENT`):**
  - Displays confirmed selling total.
  - Displays mandatory bank transfer syntax (`<phone> VE3D` or request prefix).
  - Displays bank details and operator payment instructions.
  - Security alert reminding the customer never to send debit/credit card CVV/PIN.
- **Fulfillment Panel (`FULFILLED`):**
  - Displays official CGV booking reference code (`cgv_booking_ref`).
  - Displays ticket delivery method (e.g., Zalo/SMS/Email) and timestamp.
  - Operator closing notes.

### Phase F: Customer Cancellation
- A **"Hủy Yêu Cầu Đặt Vé"** button is rendered conditionally based on state machine permissions:
  - Allowed in: `PENDING_REVIEW`, `AVAILABILITY_CONFIRMED`, and unpaid `AWAITING_CUSTOMER_PAYMENT`.
  - Disallowed once payment is confirmed or fulfillment has begun.
- Prompts customer for cancellation reason.
- Invokes `POST /api/v1/booking-requests/{id}/cancel` with `X-Booking-Request-Token`.
- Displays red terminal banner showing cancellation timestamp and notes.

---

## 4. VERIFICATION EVIDENCE

The customer booking journey was verified through a real headless Chrome CDP automated run against live backend (`http://localhost:8000`) and frontend (`http://localhost:5173`) servers:

| Step | Journey Phase | Status | Screenshot Artifact |
|---|---|---|---|
| 1 | Home Movie & Cinema Catalog | PASS | `s35_1_home_catalog.png` |
| 2 | Showtime Selection Screen | PASS | `s35_2_showtimes_page.png` |
| 3 | 2D/3D Seatmap & Quote CTA Bar | PASS | `s35_3_seat_selected_summary.png` |
| 4 | Quote DRAFT Waiting & Live Polling | PASS | `s35_4_customer_quote_draft_waiting.png` |
| 5 | Quote OFFERED Comparison & Booking Form | PASS | `s35_5_customer_quote_offered.png` |
| 6 | Booking Tracking: PENDING_REVIEW | PASS | `s35_6_booking_tracking_pending_review.png` |
| 7 | Booking Tracking: AWAITING_CUSTOMER_PAYMENT | PASS | `s35_7_customer_payment_panel.png` |
| 8 | Booking Tracking: FULFILLED CGV Code | PASS | `s35_8_customer_fulfilled_ticket.png` |
| 9 | Customer Cancellation Flow: CANCELLED_CUSTOMER | PASS | `s35_9_customer_cancelled.png` |

---

## 5. CONCLUSION

Sprint 3.5 is complete, fully tested, and meets all architectural, functional, and security guidelines. The customer journey seamlessly connects with the operator workflow from Sprint 3.4/3.4.1, enabling end-to-end booking assistance operations.
