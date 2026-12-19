# SPRINT 3.3 — API IMPLEMENTATION REPORT

**Project:** CGV 3D Booking Assistance Platform (`cgv-mcp`)  
**Sprint:** 3.3  
**Scope:** Customer & Operator REST API Endpoints (`/api/v1/booking-requests`, `/api/v1/admin/booking-requests`)  
**Status:** `COMPLETED`  
**Date:** 2026-11-27

---

## 1. IMPLEMENTED ENDPOINT REGISTRY

| Method | Path | Audience | Auth & Headers | Success Status |
| :--- | :--- | :--- | :--- | :--- |
| `POST` | `/api/v1/booking-requests` | Customer | `X-Quote-Token`, `Idempotency-Key` | `201 Created` (`200 OK` + `X-Idempotent-Replay: true` on replay) |
| `GET` | `/api/v1/booking-requests/{request_id}` | Customer | `X-Booking-Request-Token` | `200 OK` |
| `GET` | `/api/v1/booking-requests/by-quote/{quote_id}` | Customer | `X-Quote-Token` | `200 OK` |
| `POST` | `/api/v1/booking-requests/{request_id}/cancel` | Customer | `X-Booking-Request-Token` | `200 OK` |
| `GET` | `/api/v1/admin/booking-requests` | Operator | `X-Admin-Api-Key` | `200 OK` |
| `GET` | `/api/v1/admin/booking-requests/{request_id}` | Operator | `X-Admin-Api-Key` | `200 OK` |
| `PATCH` | `/api/v1/admin/booking-requests/{request_id}/status` | Operator | `X-Admin-Api-Key`, `X-Operator-Id` | `200 OK` |
| `POST` | `/api/v1/quotes/{quote_id}/accept` | Legacy (Deprecated) | `X-Quote-Token` | `200 OK` (`Deprecation: true`, `Link` header) |

Route ordering note: `/by-quote/{quote_id}` is registered prior to `/{request_id}` in `src/app/api/routes/booking_requests.py` to guarantee unambiguous path matching in FastAPI.

---

## 2. CUSTOMER API CONTRACTS & RESPONSE PRIVACY

1. **`POST /api/v1/booking-requests`**:
   - Validates `quote_id`, `expected_quote_version_id`, `customer_name` (2–128 chars), `customer_phone` (`^(0|\+84)(3|5|7|8|9)[0-9]{8}$`), optional `customer_email`, and optional `customer_notes` (max 500 chars, screened against Luhn card PANs and CVVs).
   - Returns `CustomerBookingRequestCreatedApiResponse` containing `customer_access_secret` (`cbr_sec_...`) only on initial `201 Created` or valid encrypted replay (`200 OK`) within the 15-minute TTL.
2. **`GET /api/v1/booking-requests/{request_id}`** & **`GET /api/v1/booking-requests/by-quote/{quote_id}`**:
   - Returns `CustomerBookingRequestApiResponse` (`CustomerBookingRequestDTO`).
   - Strictly excludes `customer_access_secret`, `operator_internal_notes`, `audit_trail`, `assigned_operator_id`, `fulfilling_operator_id`, `payment_evidence_ref`, `delivery_evidence_ref`, and all token hashes.
3. **`POST /api/v1/booking-requests/{request_id}/cancel`**:
   - Accepts `expected_version_id` and optional `customer_notes`.
   - Permitted in `PENDING_REVIEW`, `AVAILABILITY_CONFIRMED`, and `AWAITING_CUSTOMER_PAYMENT` (strictly while `payment_confirmed_at IS NULL`).

---

## 3. OPERATOR ADMIN API CONTRACTS

1. **`GET /api/v1/admin/booking-requests`**:
   - Protected by `verify_admin_api_key` (`X-Admin-Api-Key`).
   - Query parameters: `page` (default 1), `page_size` (default 20, max 100), `status` (9 canonical states), `is_overdue` (`true`/`false` across all 4 SLA stages), `search` (request UUID, quote UUID, customer name, phone, booking ref, operator ID, seat identity), `sort_by` (`created_at`, `updated_at`, `selling_total`), `sort_order` (`asc`/`desc`).
   - Masks customer PII via `customer_phone_masked` (`0912***678`) and `customer_email_masked` (`mi***@example.com`), and truncates `operator_internal_notes_excerpt` to 120 characters.
2. **`GET /api/v1/admin/booking-requests/{request_id}`**:
   - Returns `AdminBookingRequestDetailApiResponse` with unmasked `customer_contact`, immutable `agreed_pricing` breakdown, `assigned_operator_id`, `fulfilling_operator_id`, both `operator_internal_notes` and `operator_public_notes`, `sla_status`, all lifecycle timestamps, and full chronological `audit_trail`.
3. **`PATCH /api/v1/admin/booking-requests/{request_id}/status`**:
   - Requires `X-Admin-Api-Key` and `X-Operator-Id` (validated against `Settings.approved_operator_ids_list`).
   - Supports `CLAIM`, `START_VERIFICATION`, `CONFIRM_AVAILABILITY`, `REQUEST_PAYMENT`, `CONFIRM_PAYMENT`, `COMPLETE_FULFILLMENT`, `REJECT_UNAVAILABLE`, `REJECT_PRICE_CHANGED`, and `CANCEL_OPERATOR`.

---

## 4. ERROR CODE MAPPING (`src/app/api/errors.py`)

All domain exceptions return the standard `{"error": {"code": ..., "message": ...}, "meta": {"request_id": ...}}` envelope with `X-Request-ID` header and zero stack trace or SQL leakage:

| HTTP Status | Error Code | Trigger Condition |
| :---: | :--- | :--- |
| `401` | `ADMIN_UNAUTHORIZED` | Missing or invalid `X-Admin-Api-Key` |
| `403` | `QUOTE_ACCESS_DENIED` | Missing or invalid `X-Quote-Token` |
| `403` | `BOOKING_REQUEST_ACCESS_DENIED` | Missing or invalid `X-Booking-Request-Token` (including IDOR) |
| `403` | `UNRECOGNIZED_OPERATOR_IDENTITY` | `X-Operator-Id` or `fulfilling_operator_id` not in `APPROVED_OPERATOR_IDS` |
| `403` | `OPERATOR_NOT_ASSIGNED` | Different operator attempting verification/payment request on claimed item |
| `403` | `OPERATOR_ATTRIBUTION_MISMATCH` | `fulfilling_operator_id` does not match authenticated `X-Operator-Id` |
| `404` | `QUOTE_NOT_FOUND` | Parent quote UUID does not exist |
| `404` | `BOOKING_REQUEST_NOT_FOUND` | Booking request UUID (or request for quote) does not exist |
| `409` | `INVALID_QUOTE_STATE` | Quote is `DRAFT`, `CANCELLED`, or already `ACCEPTED` |
| `409` | `QUOTE_EXPIRED` | Quote `expires_at` has passed |
| `409` | `QUOTE_REVISED_CONCURRENTLY` | `expected_quote_version_id` mismatch |
| `409` | `IDEMPOTENCY_FINGERPRINT_MISMATCH` | Same `Idempotency-Key` reused with different quote, token, or body |
| `409` | `IDEMPOTENCY_KEY_EXPIRED` | Idempotent retry attempted after 15-minute replay TTL |
| `409` | `REQUEST_IN_PROGRESS` | Concurrent in-flight conflict (`Retry-After: 1`) |
| `409` | `REQUEST_CONCURRENCY_CONFLICT` | `expected_version_id` mismatch on BookingRequest |
| `409` | `PAYMENT_ALREADY_CONFIRMED` | Customer cancel or duplicate confirm after `payment_confirmed_at` set |
| `409` | `PAYMENT_NOT_YET_CONFIRMED` | Attempting `COMPLETE_FULFILLMENT` before `CONFIRM_PAYMENT` |
| `409` | `CANCELLATION_NOT_PERMITTED_IN_STATE` | Customer attempting cancellation during `UNDER_VERIFICATION` |
| `409` | `INVALID_STATE_TRANSITION` | Disallowed state transition in 9-state machine |
| `409` | `TERMINAL_STATE_LOCKED` | Attempting to mutate or reopen a terminal BookingRequest |
| `422` | `MISSING_IDEMPOTENCY_KEY` | Missing or malformed `Idempotency-Key` header |
| `422` | `MISSING_OPERATOR_ID` | Missing or malformed `X-Operator-Id` header |
| `422` | `MISSING_FULFILLMENT_EVIDENCE` | Incomplete mandatory fulfillment evidence fields |
| `422` | `MISSING_REASON_CODE` / `INVALID_REASON_CODE` | Missing or mismatched standardized rejection/cancellation code |
| `422` | `SENSITIVE_PAYMENT_DATA_REJECTED` | Luhn card PAN or CVV detected in notes or reference fields |

---

## 5. LIVE RUNTIME HTTP VERIFICATION EVIDENCE

Distinct from in-process ASGI tests, a live `uvicorn.Server` instance was started on a local TCP socket (`127.0.0.1:53472`) backed by PostgreSQL (`cgv_booking_dev`, isolated temporary schema migrated to head `0009`) and exercised via network `httpx.AsyncClient`:

```text
STATIC_CHECK: Zero forbidden CGV purchase calls across 107 files in src/app.
2026-11-27T19:25:21+0700 | INFO | app | Starting CGV 3D Booking Assistance API (env=development)
LIVE_HTTP POST /api/v1/booking-requests -> 201 (X-Request-ID=True)
LIVE_HTTP POST /api/v1/booking-requests (Replay) -> 200 (X-Idempotent-Replay=true)
LIVE_HTTP Operator Workflow -> 200,200,200,200,200 (status=FULFILLED)
LIVE_HTTP GET /booking-requests/{id} -> 200 (internal_notes_shielded=True)
LIVE_HTTP GET /booking-requests/by-quote/{qid} -> 200
LIVE_HTTP GET /admin/booking-requests -> 200 (masked_phone=0912***999)
LIVE_HTTP GET /admin/booking-requests/{id} -> 200 (audit_events=6)
2026-11-27T19:25:21+0700 | INFO | app | Shutdown complete for CGV 3D Booking Assistance API
```
