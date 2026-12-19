# SPRINT 3.4.1 — API CONTRACT VERIFICATION REPORT

**Project:** CGV 3D Booking Assistance Platform  
**Sprint:** 3.4.1  
**Scope:** Operator Booking Request REST Endpoints (`/api/v1/admin/booking-requests*`)  
**Status:** VERIFIED

---

## 1. VERIFIED ENDPOINTS & PAYLOAD CONTRACTS

All three endpoints were verified through both automated PostgreSQL integration tests (`tests/test_sprint3_3_booking_request_api.py`) and live HTTP calls captured via Chrome DevTools Network inspection (`chrome_e2e_results.json`) against Uvicorn on `http://127.0.0.1:8011`.

### 1.1 `GET /api/v1/admin/booking-requests`
- **Request Headers:** `X-Admin-Api-Key: <key>`, `Accept: application/json` *(Browser/runtime verified & API integration verified)*
- **Query Params Observed:** `page=1&page_size=15&sort_by=created_at&sort_order=desc` *(Browser/runtime verified)*
- **Response Envelope:** `{ "data": { "items": AdminBookingRequestSummaryDTO[], "pagination": PaginationMeta }, "meta": { "request_id": UUID } }` *(API integration verified)*
- **PII Masking Confirmed:** Response returned masked contact values rendered in browser as `0912***678` and `0988***655`. *(Browser/runtime verified & API integration verified)*
- **401 Handling:** Calling with `X-Admin-Api-Key: wrong-key` returned `HTTP 401 Unauthorized`. *(Browser/runtime verified & API integration verified)*

### 1.2 `GET /api/v1/admin/booking-requests/{request_id}`
- **Request Headers:** `X-Admin-Api-Key: <key>`, `Accept: application/json` *(Browser/runtime verified)*
- **Response Envelope:** `{ "data": AdminBookingRequestDetailDTO, "meta": { "request_id": UUID } }` *(API integration verified)*
- **Observed Payload Content:** Unmasked `customer_contact`, immutable `agreed_pricing` (ordinary + Sweet Box pair breakdown), multi-stage `sla_status`, separated `operator_internal_notes` / `operator_public_notes`, fulfillment evidence fields, `version_id`, and `audit_trail`. *(API integration verified & Browser/runtime verified)*

### 1.3 `PATCH /api/v1/admin/booking-requests/{request_id}/status`
- **Required Headers:** `X-Admin-Api-Key: <key>`, `X-Operator-Id: <approved_operator_id>`, `Content-Type: application/json` *(Browser/runtime verified & API integration verified)*
- **Verified Request Body Fields:** `expected_version_id`, `action`, `new_status`, `operator_internal_notes`, `operator_public_notes`, `cancellation_reason_code`, `payment_evidence_ref`, `cgv_booking_ref`, `cgv_purchase_at`, `fulfilling_operator_id`, `ticket_delivery_method`, `ticket_delivery_at`, `ticket_delivery_recipient`, `delivery_evidence_ref`. *(Code-inspected & Automated-test verified & API integration verified)*
- **Response Envelope:** `{ "data": AdminBookingRequestDetailDTO, "meta": { "request_id": UUID } }` *(API integration verified)*

---

## 2. HTTP ERROR CODE MATRIX VERIFICATION

| Status Code | Error Code Tested | Trigger Condition Observed | Verification Result | Verification Level |
|---|---|---|---|---|
| **401 Unauthorized** | `UNAUTHORIZED` / Admin Auth Failure | `GET /api/v1/admin/booking-requests` with `X-Admin-Api-Key: wrong-key` | Returned `401 Unauthorized`; frontend `onAuthError` clears RAM key and returns to login prompt. | API integration verified; Browser/runtime verified; Code-inspected |
| **403 Forbidden** | `UNRECOGNIZED_OPERATOR_IDENTITY` | `PATCH .../status` with `X-Operator-Id: rogue_operator` | Returned `403 Forbidden` with `{"error": {"code": "UNRECOGNIZED_OPERATOR_IDENTITY", ...}}`. | API integration verified; Browser/runtime verified |
| **403 Forbidden** | `OPERATOR_ATTRIBUTION_MISMATCH` | `COMPLETE_FULFILLMENT` where `fulfilling_operator_id != X-Operator-Id` | Returned `403 Forbidden` (`OPERATOR_ATTRIBUTION_MISMATCH`). | Automated-test verified; API integration verified |
| **409 Conflict** | `INVALID_STATE_TRANSITION` | `REQUEST_PAYMENT` from `UNDER_VERIFICATION` | Returned `409 Conflict` (`Cannot request customer payment from state 'UNDER_VERIFICATION'. Availability must be confirmed first.`). No DB mutation (`version_id` stayed `2`). | Automated-test verified; API integration verified; Browser/runtime verified |
| **409 Conflict** | `PAYMENT_NOT_YET_CONFIRMED` | `COMPLETE_FULFILLMENT` while `payment_confirmed_at IS NULL` | Returned `409 Conflict` (`PAYMENT_NOT_YET_CONFIRMED`). No DB mutation. | Automated-test verified; API integration verified |
| **409 Conflict** | `REQUEST_CONCURRENCY_CONFLICT` | Stale `expected_version_id: 1` submitted in browser after concurrent `op_linh_hn` claim updated DB to `version_id: 2` | Returned `409 Conflict` (`Expected version_id 1, but current version_id is 2.`). UI surfaced error alert without closing modal. | API integration verified; Browser/runtime verified |
| **409 Conflict** | `TERMINAL_STATE_LOCKED` | Mutation attempted on terminal request (`FULFILLED` etc.) | Returned `409 Conflict`. | Automated-test verified; API integration verified |
| **422 Unprocessable Content** | `MISSING_OPERATOR_ID` | `PATCH .../status` omitting `X-Operator-Id` header | Returned `422` (`{"error": {"code": "MISSING_OPERATOR_ID", "message": "X-Operator-Id header is required."}}`). | API integration verified; Browser/runtime verified |
| **422 Unprocessable Content** | `MISSING_FULFILLMENT_EVIDENCE` | Short `cgv_booking_ref` (`"123"`) or missing mandatory fulfillment timestamps | Rejected pre-submit in UI modal and rejected on backend (`422`). | Automated-test verified |

---

## 3. LOG & STORAGE SECRET HYGIENE VERIFICATION

- **Server Logs (`task-6873.log`):** Inspected all 40 log lines emitted during the live browser session (`GET`, `PATCH`, `OPTIONS`, `401`, `403`, `409`, `422` responses). Zero occurrences of `verify-s341-admin-key-2026`, `X-Admin-Api-Key`, `customer_access_secret`, or raw tokens. *(Browser/runtime verified)*
- **Browser Storage (`localStorage` & `sessionStorage`):** Checked programmatically before login, after login, and after page reload; `localStorage.length === 0` and `sessionStorage.length === 0`. Page reload cleared the RAM-stored credential as designed. *(Automated-test verified & Browser/runtime verified)*
