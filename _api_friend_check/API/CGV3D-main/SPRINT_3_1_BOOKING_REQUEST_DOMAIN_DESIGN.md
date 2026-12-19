# SPRINT 3.1 — BOOKING REQUEST DOMAIN ARCHITECTURE & LIFECYCLE DESIGN (REVISED)

**Project:** CGV 3D Booking Assistance Platform  
**Sprint:** 3.1  
**Phase:** Design Revision Only (NO CODE / NO MIGRATIONS)  
**Status:** DESIGN_COMPLETE_PENDING_FINAL_APPROVAL  
**Revision Date:** 2026-11-26  
**Working Directory:** `cgv-mcp/`  

---

## 1. REVISION CONTEXT & CORE PRINCIPLES

This document is the revised domain architecture for Sprint 3.1, addressing all mandatory review findings:
1. **Unified Acceptance & Request Path:** Elimination of dual paths; accepting a quote and creating a booking request is a single unified business transaction.
2. **Deterministic Idempotency & Capability Token Recovery:** Robust replay and credential recovery using `Idempotency-Key` and parent quote-token authentication.
3. **Operator Identity & MVP Attribution:** Clear differentiation between authenticated shared API keys and self-asserted operator attribution, with explicit MVP limitation boundaries.
4. **Clarified Availability Semantics:** Explicit renaming of verification state to `AVAILABILITY_CONFIRMED`, affirming zero seat locks on CGV.
5. **Immutable Price Dispute Handling:** Rejection with audit code `CGV_PRICE_DISCREPANCY` without mutating frozen terms.
6. **Operational Controls & SLAs:** Standardized reason codes, SLA overdue thresholds, and processing timeline tracking.

---

## 2. UNIFIED ACCEPTANCE & REQUEST ARCHITECTURE

### 2.1 The Single Canonical Business Path
Previously, the system permitted accepting a quote without collecting contact information. This created the possibility of "zombie" quotes (`quote_status = 'ACCEPTED'`) that operators could not fulfill.

**Revised Architecture:** There is **exactly one** valid business path to accept a quote:
```
[ Customer reviews OFFERED Quote ]
               │
               ▼ Customer provides Contact Details (Name, Phone, Email, Note)
[ POST /api/v1/booking-requests ] (Unified Atomic Acceptance & Request Creation)
               │
               ├─► Locks quote FOR UPDATE
               ├─► Verifies quote is OFFERED, unexpired, version matches
               ├─► Updates quote_status = 'ACCEPTED'
               ├─► Freezes immutable agreed pricing snapshot
               └─► Inserts booking_requests record (1-to-1 unique foreign key)
```

### 2.2 Backward Compatibility & Handling Existing Quotes
- **New Quotes:** Cannot be accepted via any other endpoint.
- **Legacy Acceptance Endpoint (`POST /api/v1/quotes/{id}/accept`):**
  - Deprecated. In Sprint 3.2, calling this endpoint without contact info returns `HTTP 422 Unprocessable Entity` with error code `CONTACT_INFO_REQUIRED_FOR_ACCEPTANCE` and a link/reference to `POST /api/v1/booking-requests`.
- **Historical Accepted Quotes (Pre-Sprint 3.1):**
  - Quotes accepted during earlier test runs or historical operations remain preserved in `booking_quotes` as read-only historical records.
  - The database unique constraint `UNIQUE (booking_quote_id)` allows existing historical quotes to have zero booking requests (optional 1-to-1: 0 or 1), but prevents any quote from ever having more than 1 request.

---

## 3. IDEMPOTENCY & CUSTOMER TOKEN RECOVERY ARCHITECTURE

### 3.1 The Network Failure / Lost Response Dilemma
When a customer submits a booking request:
1. Database commits successfully: `BookingRequestRecord` is created, `customer_token_hash` (SHA-256) is stored, quote becomes `ACCEPTED`.
2. The HTTP 201 response containing the raw `customer_access_secret` is lost due to client disconnect, WiFi drop, or timeout.
3. The client retries the submission.
4. **The Security Conflict:** The server only holds the SHA-256 hash. How does the server safely return the raw token on retry without permanently storing raw secrets in the database?

### 3.2 Dual-Layer Solution: Ephemeral Replay Cache + Parent Token Recovery

```mermaid
flowchart TD
    Client[Customer Browser] -->|1. POST with Idempotency-Key & X-Quote-Token| Gateway[API Service]
    Gateway --> CheckCache{Idempotency Cache<br/>Hit & Within 15m?}
    
    CheckCache -->|Yes: Exact Replay| ReturnReplay[Return Cached 201 Response<br/>with original customer_access_secret]
    CheckCache -->|No / Miss| LockQuote[Lock Quote & Execute Transaction]
    
    LockQuote --> CheckExisting{Booking Request<br/>Already Exists?}
    CheckExisting -->|Yes & Same X-Quote-Token| ReturnExisting[Return 200 OK<br/>Data without raw secret<br/>Authenticated via Parent Quote-Token]
    CheckExisting -->|No: First Time| CreateNew[Insert Request + Hash Token<br/>Store in Ephemeral Replay Cache 15m]
    CreateNew --> ReturnNew[Return 201 Created<br/>with raw customer_access_secret]
```

1. **Client-Supplied `Idempotency-Key` (Header):**
   - Customer client sends `Idempotency-Key: <UUIDv4>`.
   - The application records successful responses in an ephemeral `idempotency_records` table (or secure memory cache) with a strict **15-minute Time-To-Live (TTL)**.
   - If an identical request with the same `Idempotency-Key` arrives within 15 minutes, the exact encrypted response payload (including the issued `customer_access_secret`) is replayed.
2. **Dual-Authentication Recovery Fallback (Parent Quote-Token):**
   - What happens if the customer retries after 15 minutes, or loses their `customer_access_secret`?
   - The customer **already holds their original `X-Quote-Token`** from the quote creation step!
   - Public endpoint `GET /api/v1/booking-requests/by-quote/{quote_id}` accepts `X-Quote-Token: <original_quote_secret>`.
   - The server verifies the parent quote token hash. If valid, the customer can inspect their booking request status, agreed pricing, and snapshot context **without needing the request-level token**.
   - This guarantees that a customer can never be permanently locked out of their booking request even if the raw request capability token is lost.

---

## 4. OPERATOR IDENTITY & AUDITABILITY MODEL

### 4.1 MVP Constraint & Identity Decoupling
The platform currently utilizes a single shared `ADMIN_API_KEY` for administrative access. While sufficient for perimeter authentication, a shared secret cannot cryptographically establish individual identity.

### 4.2 Minimal Operator Identity Design (MVP)
For Sprint 3.1 & 3.2:
1. **Perimeter Authentication:** Verified via `X-Admin-Api-Key` against `ADMIN_API_KEY`.
2. **Operator Attribution Header:** Operator clients (e.g. Operator Dashboard) **must** supply:
   `X-Operator-Id: <operator_identifier>` (e.g., `op_minh_01`, `op_linh_hn`).
   - Format: `^[a-zA-Z0-9_-]{3,64}$`.
   - Rejected with `HTTP 422` if missing or malformed on mutating endpoints.
3. **Audit Trail Recording:** Every state transition permanently records:
   ```json
   {
     "version_id": 2,
     "timestamp": "2026-11-26T14:10:00Z",
     "action": "CLAIMED_FOR_VERIFICATION",
     "operator_id": "op_minh_01",
     "client_ip": "192.168.1.45",
     "notes": "Verified via CGV mobile app"
   }
   ```
4. **Explicit MVP Limitation Notice:**
   > [!IMPORTANT]
   > In MVP, `X-Operator-Id` provides **attribution for workflow tracking**, but does **not** provide non-repudiable individual cryptographic authentication. Any operator possessing `ADMIN_API_KEY` could theoretically spoof another operator's identifier. Full individual user accounts with RBAC and OIDC/JWT are formally deferred to Phase 4 enterprise hardening.

---

## 5. REVISED AVAILABILITY VERIFICATION SEMANTICS

### 5.1 Renaming: `AVAILABILITY_CONFIRMED`
The previously proposed status `VERIFIED_AVAILABLE` was identified as misleading because third parties might assume the platform has locked or reserved the seats.

**Revised Status:** `AVAILABILITY_CONFIRMED` (Sub-title: *Ready for manual checkout*).

### 5.2 Verification Evidence Requirements
To transition a request from `UNDER_VERIFICATION` to `AVAILABILITY_CONFIRMED`, the operator must supply:
1. `verified_at`: Server timestamp (`NOW()`).
2. `operator_notes`: Mandatory text detailing verification findings (e.g., `"Confirmed available on CGV App v2.9.4 at 14:15. Seat H01, H02 open."`).
3. Verification window validity: If the operator does not proceed to `FULFILLED` within **10 minutes**, the system flags the confirmation as stale (`is_stale_verification = true`), prompting the operator to re-check seats before spending funds on CGV.

---

## 6. IMMUTABLE PRICE CHANGE & DISPUTE WORKFLOW

### 6.1 Principle of Price Snapshot Immutability
Under no circumstances may an operator alter the `agreed_operator_selling_total_vnd` or `agreed_cgv_original_total_vnd` stored on a `BookingRequestRecord`.

### 6.2 Price Discrepancy Handling Protocol
If an operator opens CGV and discovers that CGV's official counter price has changed (e.g., holiday surcharge applied by CGV, weekend rate mismatch, or stale snapshot):

```mermaid
sequenceDiagram
    autonumber
    actor Operator as Operator
    participant System as Booking Platform
    actor Customer as Customer
    
    Operator->>System: Check CGV Official Price
    Note over Operator: CGV price is 420k, but agreed price was 385k!
    Operator->>System: PATCH /status -> REJECTED_PRICE_CHANGED<br/>Reason: CGV_PRICE_DISCREPANCY<br/>Notes: CGV added 35k holiday surcharge
    System->>System: Freeze request in terminal state<br/>Record discrepancy in audit trail
    System-->>Customer: Display rejection explanation & offer fresh quote
```

1. **Direct Rejection:** The operator transitions the request to `REJECTED_PRICE_CHANGED` with reason code `CGV_PRICE_DISCREPANCY`.
2. **Discrepancy Reporting:** The operator enters the new observed CGV price in `operator_notes`.
3. **Renegotiation Boundary:** If the customer wishes to accept the higher price, a **new quote** must be initiated from a fresh seatmap snapshot. This maintains an unblemished legal audit trail.

---

## 7. OPERATIONAL CONTROLS & SLA METRICS

### 7.1 Standardized Cancellation & Rejection Reason Codes
To enable structured reporting and eliminate ambiguous free-text cancellations, all rejections and cancellations must specify a valid `reason_code`:

| Reason Code | Applicable Status | Initiator | Description |
| :--- | :--- | :--- | :--- |
| `CUSTOMER_WITHDRAWAL` | `CANCELLED_CUSTOMER` | Customer | Customer decided not to proceed before verification. |
| `SEATS_UNAVAILABLE_CGV` | `REJECTED_UNAVAILABLE` | Operator | Seats were already purchased by another customer on CGV. |
| `CGV_PRICE_DISCREPANCY` | `REJECTED_PRICE_CHANGED` | Operator | Upstream CGV price differs from snapshot quotation. |
| `CUSTOMER_UNREACHABLE` | `CANCELLED_OPERATOR` | Operator | Customer provided invalid phone/Zalo or failed to respond. |
| `PAYMENT_UNVERIFIED` | `CANCELLED_OPERATOR` | Operator | Agreed payment was not received within the payment window. |
| `OPERATOR_SLA_TIMEOUT` | `CANCELLED_OPERATOR` | System/Operator | Request was not processed within acceptable cinema lead time. |

### 7.2 Processing Timeline Tracking
Every request tracks 5 distinct timestamps:
- `created_at`: Customer creation time.
- `claimed_at`: Operator began verification (`UNDER_VERIFICATION`).
- `verified_at`: Seats confirmed available (`AVAILABILITY_CONFIRMED`).
- `fulfilled_at`: CGV booking code entered (`FULFILLED`).
- `closed_at`: Reached any terminal state.

### 7.3 Overdue Request SLA Detection
- **Target SLA:** `BOOKING_REQUEST_SLA_MINUTES = 15`.
- Requests in `PENDING_REVIEW` or `UNDER_VERIFICATION` where `NOW() - created_at > 15 minutes` are dynamically flagged as `is_overdue = true`.
- In the Operator Dashboard, overdue requests display an amber/red pulsing warning badge to prioritize aging customer requests.
