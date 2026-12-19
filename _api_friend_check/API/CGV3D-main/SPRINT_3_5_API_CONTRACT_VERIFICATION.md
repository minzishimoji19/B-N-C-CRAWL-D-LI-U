# SPRINT 3.5 — API CONTRACT VERIFICATION REPORT

**Project:** CGV 3D Booking Assistance Platform  
**Sprint:** 3.5  
**Phase:** Customer-facing Booking Workflow  
**Document:** API Contract Verification & Alignment  
**Status:** VERIFIED & COMPLIANT

---

## 1. OBJECTIVE

This document provides a comprehensive audit of all REST API endpoints consumed by the Sprint 3.5 customer-facing booking frontend. It certifies that the frontend DTOs, request headers, error handling envelopes, and payload formats strictly adhere to the Sprint 2.6 and Sprint 3.1/3.3 backend API specifications.

---

## 2. CUSTOMER-FACING API ENDPOINTS AUDIT

### 2.1 Request Quote
- **Endpoint:** `POST /api/v1/quotes`
- **Authentication:** Public (No token required).
- **Request Body:**
  ```json
  {
    "source_snapshot_id": "cc68d548-1127-4d06-9d68-5da94150e3b1",
    "seat_identities": ["00100201", "00100202"]
  }
  ```
- **Response Status:** `201 Created`
- **Response Body (`CustomerQuoteDto` wrapped in `{ data, meta }`):**
  - Contains `quote_id`, `quote_status` (`"DRAFT"`), `customer_access_secret`, `cgv_original_total_vnd`, `expires_at`, `version_id`.
  - Frontend extracts and stores `customer_access_secret` in URL hash `#secret=...` and session memory.

### 2.2 Get Customer Quote
- **Endpoint:** `GET /api/v1/quotes/{id}`
- **Authentication:** `X-Quote-Token: <customer_access_secret>`
- **Response Status:** `200 OK`
- **Key Fields Inspected:**
  - `quote_status`: `"DRAFT"`, `"OFFERED"`, `"ACCEPTED"`, `"EXPIRED"`, `"CANCELLED"`.
  - `agreed_pricing`: When `"OFFERED"`, provides `operator_selling_total_vnd`, `price_difference_vnd`, `comparison_status`, and seat breakdown array.
  - `operator_public_notes`: Public notes from operator to customer.
  - `version_id`: Incremented version number required for optimistic concurrency on acceptance.

### 2.3 Cancel Customer Quote
- **Endpoint:** `POST /api/v1/quotes/{id}/cancel`
- **Authentication:** `X-Quote-Token: <customer_access_secret>`
- **Request Body:**
  ```json
  {
    "expected_version_id": 1,
    "cancellation_reason_code": "CUSTOMER_CANCELLED",
    "customer_notes": "Khách đổi ý không muốn đặt nữa"
  }
  ```
- **Response Status:** `200 OK` (Transitions quote to `"CANCELLED"`).

### 2.4 Create Booking Request (Quote Acceptance)
- **Endpoint:** `POST /api/v1/booking-requests`
- **Authentication:** `X-Quote-Token: <customer_access_secret>`
- **Mandatory Headers:**
  - `Content-Type: application/json`
  - `Idempotency-Key: idemp_<timestamp>_<random>`
  - `X-Quote-Token: <quote_secret>`
- **Request Body:**
  ```json
  {
    "quote_id": "093da657-54d9-4b85-bfa9-fdc22f53e683",
    "expected_quote_version_id": 2,
    "customer_name": "Nguyen Van A",
    "customer_phone": "0987654321",
    "customer_email": "nguyenvana@example.com",
    "customer_notes": "Gửi vé qua Zalo giúp mình"
  }
  ```
- **Response Status:** `201 Created`
- **Response Body (`CustomerBookingRequestCreatedDto`):**
  - `request_id`: UUID of created request.
  - `customer_access_secret`: Unique capability token for tracking the booking request.
  - `request_status`: `"PENDING_REVIEW"`.
  - `agreed_pricing`: Immutable price snapshot agreed with operator.
  - `sla_status`: Initial claim and verification deadlines.

### 2.5 Get Customer Booking Request
- **Endpoint:** `GET /api/v1/booking-requests/{id}`
- **Authentication:** `X-Booking-Request-Token: <request_access_secret>`
- **Response Status:** `200 OK`
- **Key Fields Inspected:**
  - `request_status`: Canonical lifecycle status (`PENDING_REVIEW`, `UNDER_VERIFICATION`, `AVAILABILITY_CONFIRMED`, `AWAITING_CUSTOMER_PAYMENT`, `FULFILLED`, `CANCELLED_CUSTOMER`, `REJECTED_OPERATOR`, `CANCELLED_TIMEOUT`).
  - `is_payment_confirmed`: Boolean flag.
  - `payment_requested_at`, `payment_confirmed_at`, `fulfilled_at`.
  - `operator_public_notes`: Contains bank transfer details or dispatch messages.
  - `cgv_booking_ref`: Populated upon `FULFILLED`.
  - `ticket_delivery_method`, `ticket_delivery_recipient`, `ticket_delivery_at`.
  - `version_id`: Incremented version number.

### 2.6 Cancel Customer Booking Request
- **Endpoint:** `POST /api/v1/booking-requests/{id}/cancel`
- **Authentication:** `X-Booking-Request-Token: <request_access_secret>`
- **Request Body:**
  ```json
  {
    "expected_version_id": 1,
    "customer_notes": "Lý do hủy yêu cầu"
  }
  ```
- **Response Status:** `200 OK` (Transitions status to `"CANCELLED_CUSTOMER"`).
- **Backend Guard Check:** Rejects with `409 Conflict` or `422 Unprocessable Entity` if request has progressed to payment confirmed or fulfilled.

---

## 3. ERROR RESPONSE & ENVELOPE COMPLIANCE

All customer API calls parse backend standard RFC-style error envelopes:
```json
{
  "error": {
    "code": "INVALID_TOKEN",
    "message": "Customer access token is invalid or does not match this resource.",
    "details": null
  },
  "meta": {
    "request_id": "req-12345"
  }
}
```

The frontend gracefully handles each error category:
- `401 Unauthorized` / `403 Forbidden`: Displays clear token invalidity prompt, prompting the customer to input their access secret or re-check their private link.
- `404 Not Found`: Displays user-friendly "Không tìm thấy yêu cầu đặt vé / báo giá".
- `409 Conflict` (Version mismatch or idempotency conflict): Prompts the customer to refresh the page to view current state.
- `422 Unprocessable Entity`: Form validation errors (e.g., invalid phone format, credit card pattern detected) displayed inline next to the respective input fields.

---

## 4. CONCLUSION

All customer API integrations have been verified against backend FastAPI routes and database models. The contract is 100% compliant with Sprint 3.1 specifications and Sprint 3.3 backend implementations.
