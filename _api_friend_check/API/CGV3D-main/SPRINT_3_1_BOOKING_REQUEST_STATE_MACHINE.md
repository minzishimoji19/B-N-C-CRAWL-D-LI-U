# SPRINT 3.1 — BOOKING REQUEST STATE MACHINE & OPERATIONAL CONTROLS (REVISED TARGETED DESIGN)

**Project:** CGV 3D Booking Assistance Platform  
**Sprint:** 3.1  
**Phase:** Design Revision Only (NO CODE / NO MIGRATIONS)  
**Status:** DESIGN_COMPLETE_PENDING_FINAL_APPROVAL  
**Revision Date:** 2026-11-26  
**Working Directory:** `cgv-mcp/`  

---

## 1. OBJECTIVE & REVISED BUSINESS INVARIANTS

The Booking Request state machine governs human-in-the-loop manual verification, customer payment coordination, and ticket fulfillment, strictly enforcing the following invariants:

1. **Zero Seat Locking:** Neither customer submission, operator verification, nor customer payment locks or holds inventory on CGV. The system is non-invasive and read-only with respect to CGV checkout APIs.
2. **Mandatory Human Verification:** Operators must physically check the live CGV cinema terminal before requesting customer payment or attempting fulfillment.
3. **Explicit Verification Semantics:** The state is named **`AVAILABILITY_CONFIRMED`** (not `VERIFIED_AVAILABLE`), emphasizing that seats are confirmed visible on the schedule but are **not** reserved until physical purchase.
4. **Manual Payment Verification (No Automated Gateway):** Payment verification is operator-controlled (manual check of bank transfer notification / VietQR receipt). No automated third-party payment gateways (VNPay, ZaloPay, Stripe) are integrated in MVP.
5. **Zero Automated Ticket Purchases:** No automated calls to `add_tickets`, `book_order_by_compound`, or CGV payment endpoints.
6. **Immutable Pricing on Discrepancy:** If live CGV prices have changed, operators cannot modify agreed totals; they must reject the request with code `CGV_PRICE_DISCREPANCY`.
7. **Terminal State Immutability:** Once in a terminal state, a request is permanently locked and cannot be reopened.
8. **Separation of Notes:** Private internal operator communications (`operator_internal_notes`) are strictly separated from customer-facing notices (`operator_public_notes`) and are never leaked to public endpoints.

---

## 2. REVISED STATE DEFINITIONS

The state machine defines **9 explicit states** (4 Active/In-Progress, 5 Terminal):

| State Name | Class | Description | Actor Permissions |
| :--- | :--- | :--- | :--- |
| `PENDING_REVIEW` | Active / Initial | Customer has submitted contact info and accepted quote pricing. Awaiting operator claim. | Customer (can cancel), Operator (can claim). |
| `UNDER_VERIFICATION` | Active / In-Progress | An operator has claimed the request and is inspecting live CGV inventory. | Assigned Operator only. |
| `AVAILABILITY_CONFIRMED` | Active / Confirmed | Operator verified seats are open on CGV. **Seats are NOT held.** Ready to request customer payment. | Customer (can cancel), Assigned Operator (can request payment or cancel). |
| `AWAITING_CUSTOMER_PAYMENT` | Active / Payment Pending | Operator has requested customer payment. Holds sub-state `payment_confirmed_at` to mark bank receipt before CGV checkout. | Customer (can cancel before payment confirmed), Assigned Operator (can confirm payment or cancel). |
| `FULFILLED` | **Terminal** | Operator verified payment, manually bought tickets on CGV, recorded fulfillment evidence, and delivered tickets to customer. | Read-only. |
| `REJECTED_UNAVAILABLE` | **Terminal** | Operator inspected CGV and found seats already taken by other patrons. Request closed. | Read-only. |
| `REJECTED_PRICE_CHANGED` | **Terminal** | Live CGV price differs from snapshot quotation. Request closed without altering agreed terms. | Read-only. |
| `CANCELLED_CUSTOMER` | **Terminal** | Customer withdrew the request before payment verification or checkout. | Read-only. |
| `CANCELLED_OPERATOR` | **Terminal** | Operator cancelled due to unresponsiveness, payment timeout, or SLA timeout. | Read-only. |

---

## 3. REVISED STATE TRANSITION DIAGRAM

```mermaid
stateDiagram-v2
    [*] --> PENDING_REVIEW: Customer submits Booking Request<br/>(Atomic quote accept + request creation)

    PENDING_REVIEW --> UNDER_VERIFICATION: Operator claims request<br/>[Admin Key + Whitelisted Operator ID]
    PENDING_REVIEW --> CANCELLED_CUSTOMER: Customer withdraws<br/>[Customer Token / Reason: CUSTOMER_WITHDRAWAL]
    PENDING_REVIEW --> CANCELLED_OPERATOR: Operator cancels (Claim SLA timeout)<br/>[Reason: OPERATOR_SLA_TIMEOUT]

    UNDER_VERIFICATION --> AVAILABILITY_CONFIRMED: Seats verified on CGV (No seat hold!)<br/>[Notes mandatory]
    UNDER_VERIFICATION --> REJECTED_UNAVAILABLE: Seats occupied on CGV<br/>[Code: SEATS_UNAVAILABLE_CGV]
    UNDER_VERIFICATION --> REJECTED_PRICE_CHANGED: CGV official price changed<br/>[Code: CGV_PRICE_DISCREPANCY]
    UNDER_VERIFICATION --> CANCELLED_OPERATOR: Verification abandoned / unreachable<br/>[Reason: CUSTOMER_UNREACHABLE]

    AVAILABILITY_CONFIRMED --> AWAITING_CUSTOMER_PAYMENT: Operator requests payment<br/>[payment_requested_at stamped]
    AVAILABILITY_CONFIRMED --> REJECTED_UNAVAILABLE: Seats taken before payment requested<br/>[Code: SEATS_UNAVAILABLE_CGV]
    AVAILABILITY_CONFIRMED --> CANCELLED_CUSTOMER: Customer aborts before payment<br/>[Code: CUSTOMER_WITHDRAWAL]

    AWAITING_CUSTOMER_PAYMENT --> AWAITING_CUSTOMER_PAYMENT: Operator confirms payment receipt<br/>[Action: CONFIRM_PAYMENT -> payment_confirmed_at stamped]<br/>(Customer cancellation locked, Fulfillment SLA starts)

    AWAITING_CUSTOMER_PAYMENT --> FULFILLED: Payment verified & manual CGV checkout complete<br/>[Full fulfillment evidence mandatory]
    AWAITING_CUSTOMER_PAYMENT --> CANCELLED_OPERATOR: Payment not received within Payment SLA<br/>[Code: PAYMENT_UNVERIFIED]
    AWAITING_CUSTOMER_PAYMENT --> REJECTED_UNAVAILABLE: Seats taken on CGV while awaiting payment<br/>[Code: SEATS_UNAVAILABLE_CGV]
    AWAITING_CUSTOMER_PAYMENT --> CANCELLED_CUSTOMER: Customer cancels (strictly BEFORE payment confirmed)<br/>[Code: CUSTOMER_WITHDRAWAL]

    FULFILLED --> [*]
    REJECTED_UNAVAILABLE --> [*]
    REJECTED_PRICE_CHANGED --> [*]
    CANCELLED_CUSTOMER --> [*]
    CANCELLED_OPERATOR --> [*]

    classDef terminal fill:#f3f4f6,stroke:#4b5563,stroke-width:2px,stroke-dasharray: 5 5;
    class FULFILLED,REJECTED_UNAVAILABLE,REJECTED_PRICE_CHANGED,CANCELLED_CUSTOMER,CANCELLED_OPERATOR terminal;
```

---

## 4. DETAILED STATE TRANSITION MATRIX

| From State | To State | Action / Trigger | Required Auth & Headers | Guard Conditions | Side Effects & Audit Entry |
| :--- | :--- | :--- | :--- | :--- | :--- |
| *(None)* | `PENDING_REVIEW` | Create Request | `X-Quote-Token`, `Idempotency-Key` | Quote is `OFFERED`, unexpired; valid customer name & phone. | Single atomic transaction: quote -> `ACCEPTED`; store immutable pricing; persist encrypted idempotency record; issue token. |
| `PENDING_REVIEW` | `UNDER_VERIFICATION` | Claim Request | `X-Admin-Api-Key`, `X-Operator-Id` | `operator_id` in approved whitelist; `expected_version_id` matches. | Set `assigned_operator_id`, `claimed_at = NOW()`; log audit trail. |
| `PENDING_REVIEW` | `CANCELLED_CUSTOMER` | Customer Cancel | `X-Booking-Request-Token` | Status is `PENDING_REVIEW`. | Set `closed_at = NOW()`, `cancellation_reason_code = 'CUSTOMER_WITHDRAWAL'`. |
| `PENDING_REVIEW` | `CANCELLED_OPERATOR` | Operator Cancel | `X-Admin-Api-Key`, `X-Operator-Id` | Valid `cancellation_reason_code` and internal/public notes. | Set `closed_at = NOW()`, record operator attribution. |
| `UNDER_VERIFICATION` | `AVAILABILITY_CONFIRMED` | Confirm Availability | `X-Admin-Api-Key`, `X-Operator-Id` | Operator physically checked CGV; `operator_internal_notes` required. | Set `verified_at = NOW()`. **Seats are NOT locked on CGV.** |
| `UNDER_VERIFICATION` | `REJECTED_UNAVAILABLE` | Reject Sold Out | `X-Admin-Api-Key`, `X-Operator-Id` | `cancellation_reason_code = 'SEATS_UNAVAILABLE_CGV'`. | Set `closed_at = NOW()`; transition to terminal. |
| `UNDER_VERIFICATION` | `REJECTED_PRICE_CHANGED` | Reject Price Shift | `X-Admin-Api-Key`, `X-Operator-Id` | `cancellation_reason_code = 'CGV_PRICE_DISCREPANCY'`; notes detail live CGV price. | Set `closed_at = NOW()`; agreed price untouched; transition to terminal. |
| `UNDER_VERIFICATION` | `CANCELLED_OPERATOR` | Cancel Request | `X-Admin-Api-Key`, `X-Operator-Id` | Valid reason code (`CUSTOMER_UNREACHABLE`, etc.). | Set `closed_at = NOW()`; transition to terminal. |
| `AVAILABILITY_CONFIRMED` | `AWAITING_CUSTOMER_PAYMENT` | Request Payment | `X-Admin-Api-Key`, `X-Operator-Id` | Operator prepared payment instructions; `operator_public_notes` mandatory. | Set `payment_requested_at = NOW()`. Customer status updated. |
| `AVAILABILITY_CONFIRMED` | `CANCELLED_CUSTOMER` | Customer Cancel | `X-Booking-Request-Token` | Status is `AVAILABILITY_CONFIRMED`. | Set `closed_at = NOW()`, `cancellation_reason_code = 'CUSTOMER_WITHDRAWAL'`. |
| `AVAILABILITY_CONFIRMED` | `REJECTED_UNAVAILABLE` | Seats Taken | `X-Admin-Api-Key`, `X-Operator-Id` | Seats taken before payment requested. | Set `closed_at = NOW()`, code `SEATS_UNAVAILABLE_CGV`. |
| `AWAITING_CUSTOMER_PAYMENT` | `AWAITING_CUSTOMER_PAYMENT` | Confirm Payment Receipt | `X-Admin-Api-Key`, `X-Operator-Id` | Operator verified bank transfer; `payment_confirmed_at IS NULL`. | **Stamps `payment_confirmed_at = NOW()`**. Request remains in state. Customer cancellation locked. Fulfillment SLA starts. |
| `AWAITING_CUSTOMER_PAYMENT` | `FULFILLED` | Complete CGV Purchase | `X-Admin-Api-Key`, `X-Operator-Id` | **`payment_confirmed_at IS NOT NULL`**; full fulfillment evidence provided (`cgv_booking_ref`, `cgv_purchase_at`, `fulfilling_operator_id`, `ticket_delivery_method`, `ticket_delivery_at`). | Set `fulfilled_at = NOW()`, `closed_at = NOW()`. Transition to terminal. |
| `AWAITING_CUSTOMER_PAYMENT` | `CANCELLED_CUSTOMER` | Customer Cancel | `X-Booking-Request-Token` | **Strict Guard: `payment_confirmed_at IS NULL`**. | Set `closed_at = NOW()`, `cancellation_reason_code = 'CUSTOMER_WITHDRAWAL'`. |
| `AWAITING_CUSTOMER_PAYMENT` | `CANCELLED_OPERATOR` | Payment Timeout | `X-Admin-Api-Key`, `X-Operator-Id` | Payment not received within `PAYMENT_SLA_MINUTES`; code `PAYMENT_UNVERIFIED`. | Set `closed_at = NOW()`; transition to terminal. |
| `AWAITING_CUSTOMER_PAYMENT` | `REJECTED_UNAVAILABLE` | Lost in Wait | `X-Admin-Api-Key`, `X-Operator-Id` | Seats taken on CGV while waiting for payment; code `SEATS_UNAVAILABLE_CGV`. | Set `closed_at = NOW()`; operator initiates customer refund if funds were received; terminal. |
| **ANY TERMINAL** | **ANY** | Mutate / Reopen | *None* | **FORBIDDEN.** Blocked by PostgreSQL trigger and application checks. | Raises `409 Conflict: TERMINAL_STATE_LOCKED`. |

---

## 5. PAYMENT WORKFLOW & OPERATIONAL CONTROLS

### 5.1 Business Decision: Explicit Payment Confirmation Sub-Transition
To bridge the gap between customer payment and physical CGV checkout without adding redundant top-level states:
1. **Sub-State Operation:** Within `AWAITING_CUSTOMER_PAYMENT`, the operator executes `action: "CONFIRM_PAYMENT"`.
2. **Immediate Side Effects:**
   - Stamps `payment_confirmed_at = NOW()`.
   - Freezes the customer cancellation privilege (customer receives `409 PAYMENT_ALREADY_CONFIRMED` on cancel attempts).
   - Closes the Payment SLA timer (`NOW() - payment_requested_at`).
   - Immediately starts the **Fulfillment SLA timer** (`NOW() - payment_confirmed_at`, threshold 10m).
   - Generates an audit trail entry logging operator attribution and bank verification details.
3. **No Automated Payment Gateway:** To maintain operational simplicity and avoid merchant processing overhead, customer payment is verified manually by the operator checking banking push notifications.
4. **No CGV Seat Reservation:** The customer UI displays an explicit warning:
   > *"Lưu ý: CGV không hỗ trợ giữ ghế khi chưa thanh toán. Quý khách vui lòng hoàn tất chuyển khoản trong vòng 15 phút để nhân viên xuất vé kịp thời."*

---

## 6. MULTI-STAGE OPERATIONAL SLA DEFINITIONS

Rather than relying on a single monolithic `created_at` timer, operational performance is monitored across four distinct operational stages:

```
[ Customer Submits ] ──(Claim SLA)──► [ Operator Claims ] ──(Verification SLA)──► [ Confirmed ] ──(Payment SLA)──► [ Payment Confirmed ] ──(Fulfillment SLA)──► [ CGV Purchased ]
```

### 6.1 SLA Thresholds & Timestamp Semantics

| SLA Stage | Target State | Base Timestamp | Threshold (Configurable) | Overdue Condition | Operator Dashboard Behavior |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Claim SLA** | `PENDING_REVIEW` | `created_at` | `CLAIM_SLA_MINUTES = 10` | `NOW() - created_at > 10m` | Yellow badge: "Claim Overdue (>10m)". Escalates to top of unassigned queue. |
| **Verification SLA** | `UNDER_VERIFICATION` | `claimed_at` | `VERIFICATION_SLA_MINUTES = 5` | `NOW() - claimed_at > 5m` | Amber badge: "Verification Overdue (>5m)". Prompts operator to confirm or release. |
| **Payment SLA** | `AWAITING_CUSTOMER_PAYMENT` | `payment_requested_at` | `PAYMENT_SLA_MINUTES = 15` | `NOW() - payment_requested_at > 15m` AND `payment_confirmed_at IS NULL` | Red badge: "Payment Window Expired (>15m)". Enables 1-click timeout cancellation. |
| **Fulfillment SLA** | `AWAITING_CUSTOMER_PAYMENT` (post-payment) | `payment_confirmed_at` | `FULFILLMENT_SLA_MINUTES = 10` | `NOW() - payment_confirmed_at > 10m` | Flashing red badge: "Urgent CGV Purchase Required". |

### 6.2 Showtime Urgency Lead Time
If the requested showtime is within **2 hours** of current time, the request is marked `is_urgent_showtime = true`, halving all SLA thresholds and displaying a flame icon in the dashboard.

---

## 7. OPERATOR ATTRIBUTION & WHITELIST SECURITY

### 7.1 Separation of Operator Roles: Claiming vs. Fulfilling
The domain strictly distinguishes between two operator attributions:
- **`assigned_operator_id`:** The operator who claims the request and verifies inventory on CGV.
- **`fulfilling_operator_id`:** The operator who actually executes the purchase on the CGV terminal and dispatches tickets to the customer.

### 7.2 Server Whitelist Validation
The platform uses perimeter authentication via `X-Admin-Api-Key`. To prevent arbitrary string injection and associate actions with known operators, the server enforces whitelist validation:

1. **Server Configuration Registry:**
   `APPROVED_OPERATOR_IDS` in `Settings` (e.g., `["op_minh_01", "op_linh_hn", "op_tuan_sg", "op_admin_lead"]`).
2. **Server-Side Header Check:**
   Every mutating admin request must provide `X-Operator-Id`.
   - If missing: `HTTP 422 Unprocessable Entity: MISSING_OPERATOR_ID`.
   - If not in `APPROVED_OPERATOR_IDS`: `HTTP 403 Forbidden: UNRECOGNIZED_OPERATOR_IDENTITY`.
3. **Audit Trail Recording:** The validated operator ID is permanently recorded in the audit trail entry.

### 7.3 Explicit MVP Security Limitations
> [!IMPORTANT]
> **MVP Attribution Boundary:** Because the `ADMIN_API_KEY` is shared among operators, `X-Operator-Id` provides **authorized whitelist attribution** for workflow tracking and auditing, but does **not** provide cryptographic non-repudiation (an operator possessing the shared key could specify another approved operator's ID). Full individual user accounts with distinct passwords, MFA, and JWT/OIDC authentication are formally deferred to Phase 4 enterprise hardening.

---

## 8. ATOMIC QUOTE ACCEPTANCE & TRANSACTION BOUNDARY

Quote acceptance and booking request creation are executed within a **single database transaction boundary** (`_atomic_transaction(session)`):

```python
async with _atomic_transaction(session):
    # 1. Lock parent quote FOR UPDATE
    quote = await session.execute(
        select(BookingQuoteRecord).where(BookingQuoteRecord.id == quote_id).with_for_update()
    )
    # 2. Validate quote state, version, and expiration
    ...
    # 3. Transition quote status
    quote.quote_status = "ACCEPTED"
    quote.updated_at = current_time
    
    # 4. Insert BookingRequestRecord with immutable pricing snapshot & token hash
    request_record = BookingRequestRecord(
        id=uuid4(),
        booking_quote_id=quote.id,
        source_snapshot_id=quote.source_snapshot_id,
        customer_token_hash=hashlib.sha256(raw_customer_secret.encode()).hexdigest(),
        customer_name=customer_name,
        customer_phone=customer_phone,
        agreed_cgv_original_total_vnd=quote.cgv_original_total_vnd,
        agreed_operator_selling_total_vnd=quote.operator_selling_total_vnd,
        agreed_breakdown_json=quote.quote_breakdown_json,
        request_status="PENDING_REVIEW",
        version_id=1,
        created_at=current_time,
        ...
    )
    session.add(request_record)

    # 5. Persist Idempotency Record (AES-256-GCM Encrypted at rest, 15m TTL)
    nonce, ciphertext, auth_tag = encrypt_payload_aes_gcm(response_dto.model_dump_json())
    idempotency_record = IdempotencyRecord(
        idempotency_key=idempotency_key,
        request_fingerprint=compute_request_fingerprint(method, endpoint, quote_id, x_quote_token, raw_body),
        quote_id=quote.id,
        quote_token_hash=quote.customer_token_hash,
        payload_hash=hashlib.sha256(raw_body).hexdigest(),
        response_status_code=201,
        encrypted_response_payload=ciphertext,
        nonce=nonce,
        auth_tag=auth_tag,
        expires_at=current_time + timedelta(minutes=15)
    )
    session.add(idempotency_record)

    # Transaction commits atomically
```

### 8.1 Consistency & Retry Guarantees
- **All or Nothing:** All 5 operations commit together or roll back completely. A quote cannot be marked `ACCEPTED` without an active booking request.
- **Lost Response Recovery:** If the client connection drops after commit, a retry with the same `Idempotency-Key` and matching fingerprint within 15 minutes retrieves the decrypted cached response (including the raw `customer_access_secret`).
- **Unique Constraint Defense:** `booking_requests.booking_quote_id` has a database `UNIQUE` constraint, preventing duplicate requests even under concurrent retry races.

---

## 9. EXPANDED FULFILLMENT EVIDENCE METADATA

When transitioning to `FULFILLED`, the operator must supply comprehensive evidence of ticket acquisition and dispatch. Storing only a booking reference is insufficient for auditability.

### 9.1 Mandatory Fulfillment Fields

| Field Name | Type | Constraint | Description |
| :--- | :--- | :--- | :--- |
| `cgv_booking_ref` | `VARCHAR(64)` | `NOT NULL`, Min 5 chars | Official CGV confirmation/e-ticket code (e.g. `CGV-VN-20261126-78192`). |
| `cgv_purchase_at` | `TIMESTAMPTZ` | `NOT NULL`, `<= NOW()` | Exact timestamp the operator completed checkout on the CGV terminal. |
| `fulfilling_operator_id` | `VARCHAR(64)` | `NOT NULL`, in Whitelist | Operator attribution ID of the individual who actually purchased the tickets. |
| `ticket_delivery_at` | `TIMESTAMPTZ` | `NOT NULL`, `<= NOW()` | Timestamp when tickets/barcodes were dispatched to the customer. |
| `ticket_delivery_method` | `VARCHAR(32)` | `NOT NULL`, Enum | One of: `ZALO`, `SMS`, `EMAIL`, `DIRECT_DOWNLOAD`, `PHONE_CALL`. |
| `delivery_evidence_ref` | `VARCHAR(255)` | `NULL` | Optional reference (e.g. Zalo message ID, SMS gateway message ID, or dispatch receipt log). |

### 9.2 Privacy & Security Boundary
- **Forbidden Data:** Operators and systems must **never** store customer credit/debit card numbers, CVVs, bank account login credentials, or raw payment tokens.
- Only transaction provenance and ticket dispatch evidence are retained.

---

## 10. AUDIT TRAIL SCHEMA & IDEMPOTENCY SPECIFICATION

### 10.1 Structured Audit Record Schema
Every state mutation appends a structured entry to `audit_trail_json`:
```json
{
  "version_id": 3,
  "old_state": "AWAITING_CUSTOMER_PAYMENT",
  "new_state": "FULFILLED",
  "actor_type": "OPERATOR",
  "actor_id": "op_minh_01",
  "timestamp": "2026-11-26T14:35:10Z",
  "reason_code": null,
  "operator_internal_notes": "Xuat ve thanh cong qua the tin dung cong ty tren app CGV.",
  "operator_public_notes": "Ve da duoc gui qua Zalo cua quy khach.",
  "evidence": {
    "cgv_booking_ref": "CGV-VN-20261126-78192",
    "cgv_purchase_at": "2026-11-26T14:34:00Z",
    "fulfilling_operator_id": "op_minh_01",
    "ticket_delivery_method": "ZALO",
    "ticket_delivery_at": "2026-11-26T14:35:00Z",
    "delivery_evidence_ref": "msg_zalo_8819273"
  }
}
```

### 10.2 Cryptographic Fingerprint Lifecycle & Replay Isolation
```
request_fingerprint = SHA256(
    "POST" + ":" +
    "/api/v1/booking-requests" + ":" +
    quote_id + ":" +
    SHA256(x_quote_token) + ":" +
    SHA256(request_body_bytes)
)
```

1. **Scope:** Applied to `POST /api/v1/booking-requests`.
2. **Replay Condition:** Replay occurs **only** when `Idempotency-Key` exists, `expires_at > NOW()`, and `request_fingerprint` matches stored value exactly.
3. **Fingerprint Mismatch:** If an attacker or customer submits the same `Idempotency-Key` with a different quote, different token, or different payload, the server returns `HTTP 409 Conflict: IDEMPOTENCY_FINGERPRINT_MISMATCH`. No cross-customer cached token or response can ever be retrieved.
4. **Encryption-at-Rest:** Cached response payload is stored as AES-256-GCM ciphertext (`encrypted_response_payload`, `nonce`, `auth_tag`). Decryption key is managed in server memory via environment secret (`IDEMPOTENCY_ENCRYPTION_KEY`). Plaintext tokens are never stored at rest.
5. **TTL & Cleanup:** Record automatically expires in 15 minutes (`expires_at = created_at + INTERVAL '15 minutes'`).
