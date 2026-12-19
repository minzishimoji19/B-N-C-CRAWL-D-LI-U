# SPRINT 3.1 — BOOKING REQUEST API CONTRACT SPECIFICATION (REVISED)

**Project:** CGV 3D Booking Assistance Platform  
**Sprint:** 3.1  
**Phase:** Design Revision Only (NO CODE / NO MIGRATIONS)  
**Status:** DESIGN_COMPLETE_PENDING_FINAL_APPROVAL  
**Revision Date:** 2026-11-26  
**Working Directory:** `cgv-mcp/`  

---

## 1. ENDPOINT REGISTRY & REVISED SCOPE

The API contracts reflect the unified acceptance path, cryptographic idempotency fingerprint binding with AES-256-GCM replay isolation, multi-stage customer cancellation, separated internal vs. public operator notes, and explicit payment confirmation operations.

| Method | Path | Target Audience | Auth & Attribution Headers | Primary Purpose |
| :--- | :--- | :--- | :--- | :--- |
| `POST` | `/api/v1/booking-requests` | Public Customer | `X-Quote-Token`, `Idempotency-Key` | **Unified canonical path:** Atomically accept quote & create booking request with AES-256 encrypted idempotency replay. |
| `GET` | `/api/v1/booking-requests/{id}` | Public Customer | `X-Booking-Request-Token` | Retrieve request status and public operator notes (internal notes strictly shielded). |
| `GET` | `/api/v1/booking-requests/by-quote/{quote_id}` | Public Customer | `X-Quote-Token` | **Token Recovery Fallback:** Retrieve request status using parent quote token. |
| `POST` | `/api/v1/booking-requests/{id}/cancel` | Public Customer | `X-Booking-Request-Token` | Customer cancels request in `PENDING_REVIEW`, `AVAILABILITY_CONFIRMED`, or `AWAITING_CUSTOMER_PAYMENT` (pre-payment only). |
| `GET` | `/api/v1/admin/booking-requests` | Operator | `X-Admin-Api-Key` | List requests with masked PII, filters, multi-stage SLA overdue indicators. |
| `GET` | `/api/v1/admin/booking-requests/{id}` | Operator | `X-Admin-Api-Key` | Full inspection view with unmasked PII, agreed pricing, internal/public notes, and audit trail. |
| `PATCH` | `/api/v1/admin/booking-requests/{id}/status` | Operator | `X-Admin-Api-Key`, `X-Operator-Id` | Transition request status, confirm payment, or record full fulfillment evidence with optimistic locking. |
| `POST` | `/api/v1/quotes/{id}/accept` | *(Deprecated)* | `X-Quote-Token` | **Deprecated:** Returns `422 CONTACT_INFO_REQUIRED_FOR_ACCEPTANCE`. |

---

## 2. STANDARD ERROR ENVELOPE FORMAT

All endpoints return error responses using the uniform envelope:
```json
{
  "error": {
    "code": "ERROR_CODE_STRING",
    "message": "Human-readable explanation of the error.",
    "details": null
  },
  "meta": {
    "request_id": "a98402b1-5971-419b-81e8-76ad48682a32"
  }
}
```

---

## 3. PUBLIC CUSTOMER ENDPOINTS

### 3.1 `POST /api/v1/booking-requests` (Unified Creation & Acceptance)

Atomically transitions the parent quote from `OFFERED` to `ACCEPTED`, freezes immutable agreed pricing, stores contact details, and creates a `BookingRequestRecord`.

- **Headers:**
  - `X-Quote-Token: <customer_quote_secret>` *(Required, 256-bit URL-safe token)*
  - `Idempotency-Key: <UUIDv4>` *(Required)*
  - `Content-Type: application/json`
- **Request Body (`BookingRequestCreateRequest`):**
  ```json
  {
    "quote_id": "8c86d8b0-8f96-48eb-bfb4-10646c2d1314",
    "expected_quote_version_id": 2,
    "customer_name": "Nguyen Van A",
    "customer_phone": "0912345678",
    "customer_email": "nguyenvana@example.com",
    "customer_notes": "Xin gui ma ve qua so dien thoai nay"
  }
  ```
- **Validation Rules:**
  - `quote_id`: Valid UUIDv4.
  - `expected_quote_version_id`: Positive integer; must match quote `version_id`.
  - `customer_name`: Trimmed string, min 2 chars, max 128 chars.
  - `customer_phone`: Vietnamese regex `^(0|\+84)(3|5|7|8|9)[0-9]{8}$`.
  - `customer_email`: Optional, RFC 5322 format if present, max 255 chars.
  - `customer_notes`: Optional, max 500 chars.
- **Idempotency Security & Cryptographic Fingerprint:**
  - The server computes the composite fingerprint:
    `request_fingerprint = SHA256("POST:/api/v1/booking-requests:" + quote_id + ":" + SHA256(x_quote_token) + ":" + SHA256(request_body_bytes))`
  - **Replay Protection:** If an identical request with the same `Idempotency-Key` and matching `request_fingerprint` arrives within **15 minutes**, the server decrypts the AES-256-GCM payload and returns the original response (`HTTP 200 OK`), including `customer_access_secret`.
  - **Isolation Defense:** If an incoming request reuses an `Idempotency-Key` with a different body, a different quote ID, or a different `X-Quote-Token`, the request is rejected with `HTTP 409 Conflict: IDEMPOTENCY_FINGERPRINT_MISMATCH`. No cross-customer cached response can ever be retrieved.
  - **In-flight Concurrency:** If a duplicate request arrives while the first is actively executing in a transaction, the server holds an advisory row lock or returns `HTTP 409 Conflict: REQUEST_IN_PROGRESS` (`Retry-After: 1`).
- **Success Response (`201 Created` / `200 OK` on replay):**
  ```json
  {
    "data": {
      "request_id": "f47ac10b-58cc-4372-a567-0e02b2c3d479",
      "booking_quote_id": "8c86d8b0-8f96-48eb-bfb4-10646c2d1314",
      "source_snapshot_id": "6183fc6e-578b-497d-b6a8-ca88fa37d2f9",
      "request_status": "PENDING_REVIEW",
      "agreed_pricing": {
        "cgv_original_total_vnd": 385000,
        "operator_selling_total_vnd": 370000,
        "price_difference_vnd": -15000,
        "comparison_status": "CHEAPER",
        "breakdown": {
          "ordinary_seats": [
            {
              "seat_id": "F01",
              "seat_label": "F01",
              "seat_type_code": "ST",
              "cgv_unit_price": 85000,
              "operator_unit_price": 85000
            }
          ],
          "sweetbox_pairs": [
            {
              "couple_code": "SB_H1_H2",
              "seat_ids": ["H01", "H02"],
              "seat_labels": ["H01", "H02"],
              "cgv_pair_price": 300000,
              "operator_pair_price": 285000
            }
          ]
        }
      },
      "customer_contact": {
        "customer_name": "Nguyen Van A",
        "customer_phone": "0912345678",
        "customer_email": "nguyenvana@example.com",
        "customer_notes": "Xin gui ma ve qua so dien thoai nay"
      },
      "customer_access_secret": "cbr_sec_w3R91a_VzK82nB71mP09xQ2...",
      "operator_public_notes": null,
      "created_at": "2026-11-26T14:10:00Z",
      "version_id": 1
    },
    "meta": {
      "request_id": "a98402b1-5971-419b-81e8-76ad48682a32"
    }
  }
  ```

---

### 3.2 `GET /api/v1/booking-requests/{id}` (Customer Status Check)

- **Headers:** `X-Booking-Request-Token: <customer_access_secret>` *(Required)*
- **Public Note Shielding:** Strictly returns `operator_public_notes`. **`operator_internal_notes` is NEVER present in the response schema.**
- **Success Response (`200 OK`):**
  ```json
  {
    "data": {
      "request_id": "f47ac10b-58cc-4372-a567-0e02b2c3d479",
      "request_status": "AWAITING_CUSTOMER_PAYMENT",
      "is_payment_confirmed": false,
      "agreed_pricing": {
        "cgv_original_total_vnd": 385000,
        "operator_selling_total_vnd": 370000,
        "price_difference_vnd": -15000,
        "comparison_status": "CHEAPER"
      },
      "snapshot_context": {
        "cinema_name": "CGV Vincom Dong Khoi",
        "movie_title": "Avatar: The Way of Water",
        "showtime": "2026-11-26 19:30"
      },
      "operator_public_notes": "Ghế đã được xác nhận còn trống trên CGV. Quý khách vui lòng chuyển khoản theo thông tin VietQR để tiến hành xuất vé.",
      "cgv_booking_ref": null,
      "created_at": "2026-11-26T14:10:00Z",
      "payment_requested_at": "2026-11-26T14:15:20Z",
      "updated_at": "2026-11-26T14:15:20Z"
    },
    "meta": { "request_id": "..." }
  }
  ```

---

### 3.3 `GET /api/v1/booking-requests/by-quote/{quote_id}` (Customer Token Recovery)

Allows a customer who lost their `customer_access_secret` to access their booking request status using their original `X-Quote-Token`.

- **Headers:** `X-Quote-Token: <original_quote_secret>` *(Required)*
- **Behavior:**
  - Validates `X-Quote-Token` against `booking_quotes.customer_token_hash`.
  - Retrieves the bound `BookingRequestRecord`.
  - Returns identical data to `GET /booking-requests/{id}` (excluding internal notes).

---

### 3.4 `POST /api/v1/booking-requests/{id}/cancel` (Customer Cancellation)

Allows customer cancellation across the permitted pre-payment stages.

- **Headers:** `X-Booking-Request-Token: <customer_access_secret>` *(Required)*
- **Request Body (`CustomerBookingRequestCancelRequest`):**
  ```json
  {
    "expected_version_id": 2,
    "customer_notes": "Thay doi ke hoach, khong xem phim nua"
  }
  ```
- **Allowed States:**
  - `PENDING_REVIEW`
  - `AVAILABILITY_CONFIRMED`
  - `AWAITING_CUSTOMER_PAYMENT` (strictly before operator confirms payment)
- **Concurrency & Race Condition Guard:**
  - An atomic conditional update checks:
    ```sql
    UPDATE booking_requests
    SET request_status = 'CANCELLED_CUSTOMER',
        cancellation_reason_code = 'CUSTOMER_WITHDRAWAL',
        closed_at = NOW(),
        version_id = version_id + 1
    WHERE id = :id 
      AND version_id = :expected_version_id
      AND request_status IN ('PENDING_REVIEW', 'AVAILABILITY_CONFIRMED', 'AWAITING_CUSTOMER_PAYMENT')
      AND payment_confirmed_at IS NULL;
    ```
  - If operator concurrently confirmed payment (`payment_confirmed_at IS NOT NULL`): Returns `409 Conflict: PAYMENT_ALREADY_CONFIRMED` ("Payment has already been confirmed. Cancellation is no longer permitted.").
  - If operator concurrently fulfilled or closed the request: Returns `409 Conflict: TERMINAL_STATE_LOCKED`.
  - If version mismatch: Returns `409 Conflict: REQUEST_CONCURRENCY_CONFLICT`.
- **Success Response (`200 OK`):** Updated request with `request_status = "CANCELLED_CUSTOMER"`.

---

## 4. ADMINISTRATIVE OPERATOR ENDPOINTS

### 4.1 `GET /api/v1/admin/booking-requests` (List Requests)

- **Headers:** `X-Admin-Api-Key: <ADMIN_API_KEY>`
- **Query Parameters:**
  - `status`: Optional filter (`PENDING_REVIEW`, `UNDER_VERIFICATION`, `AVAILABILITY_CONFIRMED`, `AWAITING_CUSTOMER_PAYMENT`, `FULFILLED`, `REJECTED_UNAVAILABLE`, `REJECTED_PRICE_CHANGED`, `CANCELLED_CUSTOMER`, `CANCELLED_OPERATOR`).
  - `is_overdue`: Optional boolean (`true` filters requests exceeding Claim SLA, Verification SLA, Payment SLA, or Fulfillment SLA).
  - `search`: Search by UUID, customer name, phone, or seat label.
  - `page`: 1-based index (default `1`).
  - `page_size`: Limit (default `20`, max `100`).
  - `sort_by`: `created_at` (default), `updated_at`, `selling_total`.
  - `sort_order`: `desc` (default) or `asc`.
- **PII Protection:** Returns `customer_phone_masked` (`0912***678`).
- **Response Fields:** Exposes `operator_public_notes` and brief excerpt of `operator_internal_notes`, along with stage SLA status indicators (`is_claim_overdue`, `is_verification_overdue`, `is_payment_overdue`, `is_fulfillment_overdue`).

---

### 4.2 `GET /api/v1/admin/booking-requests/{id}` (Detail View)

- **Headers:** `X-Admin-Api-Key: <ADMIN_API_KEY>`
- **PII Access:** Returns unmasked `customer_phone`, `customer_email`, and `customer_name`.
- **Notes Separation:** Returns both:
  - `operator_internal_notes`: Full internal team notes.
  - `operator_public_notes`: Customer-facing guidance.
- **Attribution Fields:**
  - `assigned_operator_id`: Operator who claimed and verified.
  - `fulfilling_operator_id`: Operator who executed CGV purchase.
- **Timeline & SLA Status:** Complete timestamps (`created_at`, `claimed_at`, `verified_at`, `payment_requested_at`, `payment_confirmed_at`, `fulfilled_at`, `closed_at`).
- **Audit Trail:** Chronological state transitions including action, operator ID, old state, new state, and evidence payload.

---

### 4.3 `PATCH /api/v1/admin/booking-requests/{id}/status` (Status Transition & Payment Confirmation)

- **Headers:**
  - `X-Admin-Api-Key: <ADMIN_API_KEY>` *(Required)*
  - `X-Operator-Id: <operator_id>` *(Required, must match whitelist in `APPROVED_OPERATOR_IDS`)*
- **Request Body (`AdminBookingRequestStatusUpdateRequest`):**
  ```json
  {
    "new_status": "FULFILLED",
    "expected_version_id": 3,
    "action": "COMPLETE_FULFILLMENT",
    "operator_internal_notes": "Thanh toan the Techcombank thanh cong. Ma ve CGV hop le.",
    "operator_public_notes": "Ve xem phim da duoc xuat thanh cong. Chuc quy khach xem phim vui ve!",
    "cancellation_reason_code": null,
    "cgv_booking_ref": "CGV-VN-20261126-78192",
    "cgv_purchase_at": "2026-11-26T14:34:00Z",
    "fulfilling_operator_id": "op_minh_01",
    "ticket_delivery_method": "ZALO",
    "ticket_delivery_at": "2026-11-26T14:35:00Z",
    "delivery_evidence_ref": "msg_zalo_8819273"
  }
  ```

#### Operation 1: Payment Confirmation (Before CGV Purchase)
When customer payment arrives via bank transfer, the operator confirms payment *before* buying tickets on CGV:
- **Request:**
  ```json
  {
    "action": "CONFIRM_PAYMENT",
    "expected_version_id": 2,
    "operator_internal_notes": "Da nhan du 370.000d qua VietQR Techcombank giao dich #88129",
    "operator_public_notes": "Da nhan thanh toan. Nhan vien dang tien hanh xuat ve qua CGV."
  }
  ```
- **Behavior:**
  - Validates `request_status == 'AWAITING_CUSTOMER_PAYMENT'` and `payment_confirmed_at IS NULL`.
  - Stamps `payment_confirmed_at = NOW()`.
  - Request **remains in status `AWAITING_CUSTOMER_PAYMENT`**.
  - Closes the Payment SLA timer; **starts the Fulfillment SLA timer** (`NOW() - payment_confirmed_at`, threshold 10m).
  - Immediately locks out customer cancellation.
  - Appends audit entry with action `PAYMENT_CONFIRMED`.

#### Operation 2: Final Fulfillment (After CGV Purchase)
Once tickets are purchased and dispatched:
- **Request:**
  - `new_status: "FULFILLED"`
  - `fulfilling_operator_id`: Whitelisted operator ID who completed the purchase.
  - `cgv_booking_ref`: Official CGV code (min 5 chars).
  - `cgv_purchase_at`: Timestamp of CGV checkout.
  - `ticket_delivery_method`: Enum (`ZALO`, `SMS`, `EMAIL`, `DIRECT_DOWNLOAD`, `PHONE_CALL`).
  - `ticket_delivery_at`: Timestamp tickets were sent to customer.
- **Behavior:**
  - Validates `payment_confirmed_at IS NOT NULL`.
  - Validates `fulfilling_operator_id` in approved whitelist.
  - Stamps `fulfilled_at = NOW()` and `closed_at = NOW()`.
  - Transitions to terminal state `FULFILLED`.

#### Operation 3: Rejections and Cancellations
- **Rejection/Cancellation Request:**
  - `new_status`: One of `REJECTED_UNAVAILABLE`, `REJECTED_PRICE_CHANGED`, `CANCELLED_OPERATOR`.
  - `cancellation_reason_code`: Mandatory valid enum (`SEATS_UNAVAILABLE_CGV`, `CGV_PRICE_DISCREPANCY`, `CUSTOMER_UNREACHABLE`, `PAYMENT_UNVERIFIED`, `OPERATOR_SLA_TIMEOUT`).
  - `operator_internal_notes`: Mandatory explanation of rejection.
  - `operator_public_notes`: Mandatory customer-facing notice.

- **Error Codes:**
  - `401`: `ADMIN_UNAUTHORIZED`.
  - `403`: `UNRECOGNIZED_OPERATOR_IDENTITY` (`X-Operator-Id` not in approved whitelist).
  - `422`: `MISSING_OPERATOR_ID` (`X-Operator-Id` header missing or malformed).
  - `422`: `MISSING_FULFILLMENT_EVIDENCE` (Missing `cgv_booking_ref`, `cgv_purchase_at`, `fulfilling_operator_id`, or `ticket_delivery_method` when fulfilling).
  - `422`: `MISSING_REASON_CODE` (Reason code missing on rejection/cancellation).
  - `409`: `PAYMENT_NOT_YET_CONFIRMED` (Attempting to fulfill before payment confirmation).
  - `409`: `TERMINAL_STATE_LOCKED` (Attempting to mutate a terminal request).
  - `409`: `REQUEST_CONCURRENCY_CONFLICT` (`expected_version_id` mismatch).
