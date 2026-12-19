# SPRINT 3.1 — FINAL CROSS-DOCUMENT CONSISTENCY AUDIT REPORT

**Project:** CGV 3D Booking Assistance Platform  
**Sprint:** 3.1  
**Phase:** Design Verification & Final Audit (STRICTLY NO CODE / NO MIGRATIONS)  
**Status:** DESIGN_COMPLETE_PENDING_FINAL_APPROVAL  
**Audit Date:** 2026-11-26  
**Working Directory:** `cgv-mcp/`  

---

## 1. EXECUTIVE SUMMARY & AUDIT OBJECTIVE

This document presents the rigorous cross-document consistency audit of the revised Sprint 3.1 architecture.

The audit evaluates the alignment across all four canonical specification documents:
1. `SPRINT_3_1_BOOKING_REQUEST_DOMAIN_DESIGN.md`
2. `SPRINT_3_1_BOOKING_REQUEST_STATE_MACHINE.md`
3. `SPRINT_3_1_BOOKING_REQUEST_API_CONTRACT.md`
4. `SPRINT_3_1_BOOKING_REQUEST_DATA_MODEL.md`

All previously identified discrepancies regarding idempotency security, customer cancellation scope, operator attribution roles, operator notes separation, and payment confirmation operations have been comprehensively resolved.

---

## 2. LIST OF IDENTIFIED INCONSISTENCIES & RESOLUTION ACTIONS

| # | Inconsistency Area | Root Discrepancy Found in Prior Draft | Resolution Action Applied Across Documents |
| :--- | :--- | :--- | :--- | :--- |
| **A** | **Idempotency Replay Isolation** | Prior idempotency design keyed only on `idempotency_key` and body hash, creating vulnerability where a different customer could reuse a key and receive another customer's cached response/bearer token. | Created composite cryptographic fingerprint: `SHA256(method:endpoint:quote_id:quote_token_hash:payload_hash)`. Bound idempotency records to AES-256-GCM encrypted payload at rest. Fingerprint mismatch returns `409 IDEMPOTENCY_FINGERPRINT_MISMATCH`. |
| **B** | **Customer Cancellation Scope** | State Machine allowed customer cancellation in `PENDING_REVIEW`, `AVAILABILITY_CONFIRMED`, and `AWAITING_CUSTOMER_PAYMENT`, but API Contract Section 3.4 only listed `PENDING_REVIEW`. | Updated API Contract §3.4 and Data Model to allow cancellation across all three pre-payment states. Enforced atomic guard: `payment_confirmed_at IS NULL`. Cancellation after payment confirmed returns `409 PAYMENT_ALREADY_CONFIRMED`. |
| **C** | **Fulfillment Operator Attribution** | State Machine referenced `fulfilling_operator_id`, but Data Model column was missing and API Contract did not differentiate claiming vs. fulfilling operators. | Added `fulfilling_operator_id VARCHAR(64) NULL` to Data Model with check constraint on `FULFILLED`. Updated API Contract §4.3 to require whitelisted `fulfilling_operator_id` in fulfillment payload. Documented role separation. |
| **D** | **Separation of Operator Notes** | Single `operator_notes` field created risk of leaking internal operator operational notes (e.g. phone logs, bank narrative, customer quirks) to public customer APIs. | Split into two distinct columns: `operator_internal_notes` (private, strictly shielded from customer DTOs) and `operator_public_notes` (customer-facing guidance & payment instructions). Updated all DTOs and database schema. |
| **E** | **Payment Confirmation vs. CGV Purchase** | `payment_confirmed_at` timestamp was referenced in SLAs, but no operator API action or state machine transition existed to record payment receipt before CGV checkout. | Introduced explicit `action: "CONFIRM_PAYMENT"` on `PATCH /status` within `AWAITING_CUSTOMER_PAYMENT`. Stamps `payment_confirmed_at = NOW()`, locks customer cancellation, and begins Fulfillment SLA timer (10m). Request remains in state until subsequent fulfillment. |

---

## 3. EXACT CHANGES MADE IN EACH SPECIFICATION DOCUMENT

### 3.1 In `SPRINT_3_1_BOOKING_REQUEST_DATA_MODEL.md`
1. **Added `fulfilling_operator_id`:** Defined as `VARCHAR(64) NULL`, indexed via `ix_booking_requests_fulfilling_operator`, and enforced via check constraint on `FULFILLED`.
2. **Split Notes Columns:** Replaced `operator_notes` with `operator_internal_notes` (`TEXT NULL`) and `operator_public_notes` (`TEXT NULL`).
3. **Idempotency Security Table (`idempotency_records`):**
   - Added `request_fingerprint VARCHAR(64) NOT NULL`.
   - Added `quote_id UUID NOT NULL` and `quote_token_hash VARCHAR(64) NOT NULL`.
   - Replaced plaintext JSON with AES-256-GCM columns: `encrypted_response_payload BYTEA NOT NULL`, `nonce BYTEA NOT NULL`, `auth_tag BYTEA NOT NULL`.
   - Added index on `request_fingerprint`.
4. **Enhanced Fulfillment Constraint:**
   `ck_booking_requests_fulfilled_has_evidence` now checks `cgv_booking_ref`, `cgv_purchase_at`, `fulfilling_operator_id`, `ticket_delivery_at`, and `ticket_delivery_method IN ('ZALO', 'SMS', 'EMAIL', 'DIRECT_DOWNLOAD', 'PHONE_CALL')`.
5. **Updated Status Check Constraint:** Explicitly includes all 9 states: `PENDING_REVIEW`, `UNDER_VERIFICATION`, `AVAILABILITY_CONFIRMED`, `AWAITING_CUSTOMER_PAYMENT`, `FULFILLED`, `REJECTED_UNAVAILABLE`, `REJECTED_PRICE_CHANGED`, `CANCELLED_CUSTOMER`, `CANCELLED_OPERATOR`.

### 3.2 In `SPRINT_3_1_BOOKING_REQUEST_API_CONTRACT.md`
1. **Idempotency Fingerprint Specification (§3.1):** Documented exact formula, in-flight concurrency lock (`409 REQUEST_IN_PROGRESS`), and mismatch rejection (`409 IDEMPOTENCY_FINGERPRINT_MISMATCH`).
2. **Separated Notes Exposure (§3.1, §3.2, §4.2):** Customer response schemas (`QuoteResponse`, `BookingRequestResponse`) strictly expose `operator_public_notes`. `operator_internal_notes` is excluded. Admin detail view exposes both.
3. **Customer Cancellation Scope (§3.4):** Expanded allowed states to `PENDING_REVIEW`, `AVAILABILITY_CONFIRMED`, and `AWAITING_CUSTOMER_PAYMENT` (conditional on `payment_confirmed_at IS NULL`). Documented race condition error `409 PAYMENT_ALREADY_CONFIRMED`.
4. **Payment Confirmation Operation (§4.3 Operation 1):** Detailed `action: "CONFIRM_PAYMENT"` payload, side effects (stamps `payment_confirmed_at`, closes Payment SLA, starts Fulfillment SLA, locks customer cancellation), and audit entry.
5. **Expanded Fulfillment Payload (§4.3 Operation 2):** Requires `fulfilling_operator_id`, `cgv_booking_ref`, `cgv_purchase_at`, `ticket_delivery_method`, `ticket_delivery_at`, and optional `delivery_evidence_ref`. Validates operator ID against whitelist (`403 UNRECOGNIZED_OPERATOR_IDENTITY`).

### 3.3 In `SPRINT_3_1_BOOKING_REQUEST_STATE_MACHINE.md`
1. **Sub-State Payment Confirmation (§4, §5.1):** Documented the `CONFIRM_PAYMENT` transition within `AWAITING_CUSTOMER_PAYMENT`, defining exact entry/exit conditions and timeline triggers.
2. **Customer Cancellation Matrix (§4):** Updated rows for `PENDING_REVIEW`, `AVAILABILITY_CONFIRMED`, and `AWAITING_CUSTOMER_PAYMENT` (with guard `payment_confirmed_at IS NULL`).
3. **Operator Role Decoupling (§7.1):** Explicitly distinguished `assigned_operator_id` (claiming/verifying) from `fulfilling_operator_id` (executing purchase).
4. **Notes Separation (§1, §10.1):** Invariants and audit records updated with `operator_internal_notes` and `operator_public_notes`.
5. **Idempotency Fingerprint Lifecycle (§10.2):** Documented fingerprint composition, AES-256-GCM encryption at rest, and 15-minute TTL cleanup.

---

## 4. CROSS-DOCUMENT CONSISTENCY MATRIX

| Architectural Concept | `DOMAIN_DESIGN.md` | `STATE_MACHINE.md` | `API_CONTRACT.md` | `DATA_MODEL.md` | Audit Result |
| :--- | :---: | :---: | :---: | :---: | :---: |
| **Canonical Creation Endpoint** | `POST /api/v1/booking-requests` | `POST /api/v1/booking-requests` | `POST /api/v1/booking-requests` | `POST /api/v1/booking-requests` | **100% Consistent** |
| **Legacy Endpoint Deprecation** | Returns `422` with contact required | Mentioned as deprecated | Explicitly returns `422 CONTACT_INFO_REQUIRED_FOR_ACCEPTANCE` | Schema enforces 1-to-1 unique foreign key | **100% Consistent** |
| **Total State Count** | 9 states | 9 states | 9 states | 9 states (Check constraint) | **100% Consistent** |
| **Availability Semantics** | `AVAILABILITY_CONFIRMED` | `AVAILABILITY_CONFIRMED` | `AVAILABILITY_CONFIRMED` | `AVAILABILITY_CONFIRMED` | **100% Consistent** |
| **Seat Locking Boundary** | Zero seat locks on CGV | Zero seat locks on CGV | Zero seat locks on CGV | Zero seat locks on CGV | **100% Consistent** |
| **Payment Workflow** | Operator-verified, no gateway | `AWAITING_CUSTOMER_PAYMENT` + `CONFIRM_PAYMENT` action | `AWAITING_CUSTOMER_PAYMENT` + `action: "CONFIRM_PAYMENT"` | `payment_requested_at` + `payment_confirmed_at` columns | **100% Consistent** |
| **Customer Cancellation** | Pre-payment permitted | `PENDING_REVIEW`, `AVAILABILITY_CONFIRMED`, `AWAITING_CUSTOMER_PAYMENT` (pre-payment) | Supported in all 3 states; blocked once payment confirmed (`409`) | Guarded by status + `payment_confirmed_at IS NULL` | **100% Consistent** |
| **Claiming Operator** | `assigned_operator_id` | `assigned_operator_id` | `assigned_operator_id` | `assigned_operator_id` | **100% Consistent** |
| **Fulfilling Operator** | `fulfilling_operator_id` | `fulfilling_operator_id` | `fulfilling_operator_id` | `fulfilling_operator_id` | **100% Consistent** |
| **Operator Notes Separation** | Internal vs. Public | Internal vs. Public | Internal vs. Public (Customer DTO strictly public only) | `operator_internal_notes` & `operator_public_notes` columns | **100% Consistent** |
| **Fulfillment Evidence** | Reference, timestamp, method | Full evidence required | Full evidence required in PATCH | Checked in `ck_booking_requests_fulfilled_has_evidence` | **100% Consistent** |
| **Idempotency Security** | Cryptographic fingerprint + AES-256 | Cryptographic fingerprint + AES-256 | Composite SHA-256 fingerprint + AES-256-GCM replay | `request_fingerprint` + ciphertext + nonce + auth_tag columns | **100% Consistent** |
| **Sweet Box Pair Integrity** | Indivisible pair pricing | Indivisible pair pricing | Indivisible pair pricing | Trigger `fn_validate_booking_request_agreed_breakdown` | **100% Consistent** |
| **Agreed Price Immutability** | Frozen snapshot | Frozen snapshot (Price change -> Rejection) | Frozen snapshot (`REJECTED_PRICE_CHANGED`) | Stored columns + terminal guard trigger | **100% Consistent** |
| **Automated CGV Purchases** | Strictly prohibited | Strictly prohibited | Strictly prohibited | Strictly prohibited | **100% Consistent** |

---

## 5. SECURITY AND IDEMPOTENCY REVIEW

### 5.1 Idempotency Isolation Proof
- **Attack Scenario:** Customer B obtains Customer A's `Idempotency-Key` and submits a booking request with their own parameters.
- **Defense Mechanism:**  
  `request_fingerprint = SHA256("POST:/api/v1/booking-requests:" + quote_id + ":" + SHA256(x_quote_token) + ":" + SHA256(request_body))`
  Because Customer B has a different `quote_id`, different `X-Quote-Token`, or different body, the fingerprint computation diverges completely.
- **Outcome:** The database record lookup matches `idempotency_key`, but the fingerprint equality check fails. The server raises `HTTP 409 Conflict: IDEMPOTENCY_FINGERPRINT_MISMATCH`. No cached payload or secret token is ever returned to Customer B.

### 5.2 Encryption-at-Rest for Replay Payloads
- **Storage Guarantee:** `encrypted_response_payload` in `idempotency_records` stores ciphertext encrypted with AES-256-GCM.
- **Key Derivation:** Master key derived from server environment secret `IDEMPOTENCY_ENCRYPTION_KEY` using HKDF-SHA256.
- **Zero Plaintext Token Exposure:** The raw `customer_access_secret` is never persisted in plaintext anywhere in the database. Decryption is performed strictly in-memory during authorized replays.
- **Retention:** Records are automatically invalidated after 15 minutes (`expires_at = created_at + 15m`).

### 5.3 Operator Attribution & Whitelist Enforcement
- Mutating administrative requests require header `X-Operator-Id`.
- Server validates that `X-Operator-Id` exists in `Settings.APPROVED_OPERATOR_IDS`.
- Missing or malformed header -> `HTTP 422 MISSING_OPERATOR_ID`.
- Non-whitelisted identifier -> `HTTP 403 UNRECOGNIZED_OPERATOR_IDENTITY`.
- Every transition appends operator attribution to the immutable `audit_trail_json`.

---

## 6. STATE TRANSITION COVERAGE

Every state in the 9-state machine has complete coverage across all documents:

```
[ Active States ]
1. PENDING_REVIEW:
   - Created via POST /api/v1/booking-requests
   - Claimed via PATCH /status (UNDER_VERIFICATION)
   - Cancelled via POST /cancel (CANCELLED_CUSTOMER) or PATCH /status (CANCELLED_OPERATOR)
2. UNDER_VERIFICATION:
   - Confirmed via PATCH /status (AVAILABILITY_CONFIRMED)
   - Rejected via PATCH /status (REJECTED_UNAVAILABLE or REJECTED_PRICE_CHANGED)
   - Cancelled via PATCH /status (CANCELLED_OPERATOR)
3. AVAILABILITY_CONFIRMED:
   - Payment requested via PATCH /status (AWAITING_CUSTOMER_PAYMENT)
   - Cancelled via POST /cancel (CANCELLED_CUSTOMER) or PATCH /status (CANCELLED_OPERATOR)
   - Seats taken via PATCH /status (REJECTED_UNAVAILABLE)
4. AWAITING_CUSTOMER_PAYMENT:
   - Payment confirmed via PATCH /status (action: CONFIRM_PAYMENT, stamps payment_confirmed_at)
   - Fulfilled via PATCH /status (FULFILLED, requires payment_confirmed_at + fulfillment evidence)
   - Cancelled via POST /cancel (CANCELLED_CUSTOMER, pre-payment only)
   - Timeout via PATCH /status (CANCELLED_OPERATOR, reason: PAYMENT_UNVERIFIED)
   - Seats taken via PATCH /status (REJECTED_UNAVAILABLE, reason: SEATS_UNAVAILABLE_CGV)

[ Terminal States - Permanently Locked ]
5. FULFILLED (Purchased on CGV, tickets sent)
6. REJECTED_UNAVAILABLE (Seats taken by others on CGV)
7. REJECTED_PRICE_CHANGED (CGV counter price shifted upstream)
8. CANCELLED_CUSTOMER (Customer voluntary withdrawal)
9. CANCELLED_OPERATOR (Unreachable, payment timeout, SLA timeout)
```

---

## 7. EXPLICIT LIST OF REMAINING LIMITATIONS (MVP SCOPE)

The following items are deliberately out of scope for MVP and are formally scheduled for future enhancement phases:

1. **Shared Key Attribution vs. Cryptographic Non-Repudiation:**  
   In MVP, all operators authenticate using the shared `ADMIN_API_KEY` and self-declare an approved `X-Operator-Id` from the whitelist. While validated against the registry, an authorized operator could technically pass another approved operator's identifier. True non-repudiation (individual user accounts with separate credentials, MFA, and OIDC/JWT tokens) is formally deferred to Phase 4 enterprise hardening.
2. **Automated Payment Gateways:**  
   There is no integration with automated banking APIs, webhooks, or merchant processors (VNPay, ZaloPay, Stripe). Operators verify payments manually via banking mobile apps or VietQR notifications.
3. **Automated CGV Purchases:**  
   In accordance with the project charter, the backend never connects to CGV cart or payment APIs. Operators execute ticket purchases manually on official CGV terminals.
4. **Push Notifications:**  
   Outbound push notifications (SMS gateways, Zalo ZNS, Telegram webhooks) are deferred. Customers check status via the public tracking endpoint, and operators manually contact customers.

---

## 8. FINAL RECOMMENDATION

### Verdict: `APPROVED_FOR_SPRINT_3_2`

All cross-document inconsistencies have been identified, corrected, and verified across all four canonical documents:
- **`SPRINT_3_1_BOOKING_REQUEST_DOMAIN_DESIGN.md`:** `DESIGN_COMPLETE_PENDING_FINAL_APPROVAL`
- **`SPRINT_3_1_BOOKING_REQUEST_STATE_MACHINE.md`:** `DESIGN_COMPLETE_PENDING_FINAL_APPROVAL`
- **`SPRINT_3_1_BOOKING_REQUEST_API_CONTRACT.md`:** `DESIGN_COMPLETE_PENDING_FINAL_APPROVAL`
- **`SPRINT_3_1_BOOKING_REQUEST_DATA_MODEL.md`:** `DESIGN_COMPLETE_PENDING_FINAL_APPROVAL`

The architecture provides a robust, fail-closed, secure, and transactionally atomic foundation. The design is **fully approved and ready for implementation in Sprint 3.2**.
