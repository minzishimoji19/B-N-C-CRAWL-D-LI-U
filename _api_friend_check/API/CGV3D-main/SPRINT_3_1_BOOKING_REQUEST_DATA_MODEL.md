# SPRINT 3.1 — BOOKING REQUEST DATA MODEL & SCHEMA SPECIFICATION (REVISED)

**Project:** CGV 3D Booking Assistance Platform  
**Sprint:** 3.1  
**Phase:** Design Revision Only (NO CODE / NO MIGRATIONS)  
**Status:** DESIGN_COMPLETE_PENDING_FINAL_APPROVAL  
**Revision Date:** 2026-11-26  
**Working Directory:** `cgv-mcp/`  

---

## 1. REVISED RELATIONAL ARCHITECTURE

The revised data model introduces two persistent structures:
1. **`booking_requests` Table:** Primary business entity for customer booking requests, frozen agreed pricing, separated internal/public notes, distinct claiming and fulfilling operator attribution, and fulfillment lifecycle.
2. **`idempotency_records` Table:** Ephemeral replay table with a 15-minute TTL, encrypted payload at rest (AES-256-GCM), and cryptographic request fingerprint binding.

```mermaid
erDiagram
    cgv_source_snapshots ||--o{ booking_quotes : "originates"
    cgv_source_snapshots ||--o{ booking_requests : "references snapshot context"
    booking_quotes ||--|| booking_requests : "1-to-1 unique foreign key"
    booking_requests ||--o{ idempotency_records : "replay protected"

    booking_requests {
        uuid id PK
        uuid booking_quote_id FK,UK "1-to-1 unique"
        uuid source_snapshot_id FK
        varchar customer_token_hash "SHA-256 capability hash"
        varchar customer_name "Sanitized name"
        varchar customer_phone "Indexed for search"
        varchar customer_email "Optional"
        text customer_notes "Customer instructions"
        bigint agreed_cgv_original_total_vnd "Frozen original price"
        bigint agreed_operator_selling_total_vnd "Frozen selling price"
        bigint agreed_price_difference_vnd "Computed/Stored difference"
        varchar agreed_comparison_status "CHEAPER | EQUAL | MORE_EXPENSIVE"
        jsonb agreed_breakdown_json "Ordinary seats + Sweet Box pairs"
        varchar request_status "PENDING_REVIEW | AVAILABILITY_CONFIRMED | AWAITING_CUSTOMER_PAYMENT | ..."
        varchar cancellation_reason_code "Standardized enum"
        integer version_id "Optimistic locking counter"
        varchar assigned_operator_id "Claiming operator attribution (Whitelisted)"
        varchar fulfilling_operator_id "Fulfilling operator attribution (Whitelisted)"
        text operator_internal_notes "Private operator notes (Never exposed to customer)"
        text operator_public_notes "Customer-facing notes & payment instructions"
        varchar cgv_booking_ref "CGV booking confirmation"
        timestamptz cgv_purchase_at "CGV terminal checkout time"
        timestamptz ticket_delivery_at "Ticket dispatch time"
        varchar ticket_delivery_method "ZALO | SMS | EMAIL | DIRECT_DOWNLOAD | PHONE_CALL"
        varchar delivery_evidence_ref "Message ID / Transmission reference"
        jsonb audit_trail_json "Chronological state transitions"
        timestamptz created_at
        timestamptz updated_at
        timestamptz claimed_at
        timestamptz verified_at
        timestamptz payment_requested_at
        timestamptz payment_confirmed_at
        timestamptz fulfilled_at
        timestamptz closed_at
    }

    idempotency_records {
        varchar idempotency_key PK
        varchar request_fingerprint "SHA256(method:endpoint:quote_id:token_hash:payload_hash)"
        uuid quote_id "Bound quote ID"
        varchar quote_token_hash "Bound customer quote token hash"
        varchar payload_hash "SHA-256 of request body"
        integer response_status_code "e.g. 201"
        bytea encrypted_response_payload "AES-256-GCM ciphertext"
        bytea nonce "12-byte GCM IV"
        bytea auth_tag "16-byte GCM Tag"
        timestamptz created_at
        timestamptz expires_at "NOW() + 15 minutes"
    }
```

---

## 2. REVISED TABLE SPECIFICATION (`booking_requests`)

### 2.1 Column Definitions

| Column Name | Type | Nullable | Default | Description |
| :--- | :--- | :--- | :--- | :--- |
| `id` | `UUID` | `NOT NULL` | `gen_random_uuid()` | Primary Key (UUIDv4). |
| `booking_quote_id` | `UUID` | `NOT NULL` | - | Foreign Key -> `booking_quotes(id) ON DELETE RESTRICT`. **UNIQUE constraint**. |
| `source_snapshot_id` | `UUID` | `NOT NULL` | - | Foreign Key -> `cgv_source_snapshots(id) ON DELETE RESTRICT`. |
| `customer_token_hash` | `VARCHAR(64)` | `NOT NULL` | - | SHA-256 hash of the customer access secret. |
| `customer_name` | `VARCHAR(128)` | `NOT NULL` | - | Customer full name. |
| `customer_phone` | `VARCHAR(32)` | `NOT NULL` | - | Customer contact phone number. |
| `customer_email` | `VARCHAR(255)` | `NULL` | `NULL` | Optional email address. |
| `customer_notes` | `TEXT` | `NULL` | `NULL` | Optional customer notes/requests. |
| `agreed_cgv_original_total_vnd` | `BIGINT` | `NOT NULL` | - | Frozen source CGV total price at agreement. |
| `agreed_operator_selling_total_vnd` | `BIGINT` | `NOT NULL` | - | Frozen operator selling total price agreed by customer. |
| `agreed_price_difference_vnd` | `BIGINT` | `NOT NULL` | `GENERATED ALWAYS AS (agreed_operator_selling_total_vnd - agreed_cgv_original_total_vnd) STORED` | Persisted price differential. |
| `agreed_comparison_status` | `VARCHAR(32)` | `NOT NULL` | - | `'CHEAPER'`, `'EQUAL'`, or `'MORE_EXPENSIVE'`. |
| `agreed_breakdown_json` | `JSONB` | `NOT NULL` | - | Itemized ordinary seats and Sweet Box pairs. |
| `request_status` | `VARCHAR(32)` | `NOT NULL` | `'PENDING_REVIEW'` | Lifecycle status string (9 states). |
| `cancellation_reason_code` | `VARCHAR(32)` | `NULL` | `NULL` | Standard reason enum if cancelled or rejected. |
| `version_id` | `INTEGER` | `NOT NULL` | `1` | Optimistic locking version counter. |
| `assigned_operator_id` | `VARCHAR(64)` | `NULL` | `NULL` | Claiming operator attribution (Whitelisted). |
| `fulfilling_operator_id` | `VARCHAR(64)` | `NULL` | `NULL` | Purchasing/Fulfilling operator attribution (Whitelisted, required when `FULFILLED`). |
| `operator_internal_notes` | `TEXT` | `NULL` | `NULL` | Private operator notes (never exposed via public customer APIs). |
| `operator_public_notes` | `TEXT` | `NULL` | `NULL` | Customer-visible progress updates and payment instructions. |
| `cgv_booking_ref` | `VARCHAR(64)` | `NULL` | `NULL` | Official CGV ticket/booking reference. |
| `cgv_purchase_at` | `TIMESTAMPTZ` | `NULL` | `NULL` | Exact timestamp operator completed CGV checkout. |
| `ticket_delivery_at` | `TIMESTAMPTZ` | `NULL` | `NULL` | Timestamp tickets were sent to customer. |
| `ticket_delivery_method` | `VARCHAR(32)` | `NULL` | `NULL` | Delivery channel: `ZALO`, `SMS`, `EMAIL`, `DIRECT_DOWNLOAD`, `PHONE_CALL`. |
| `delivery_evidence_ref` | `VARCHAR(255)` | `NULL` | `NULL` | Message transmission ID or receipt reference. |
| `audit_trail_json` | `JSONB` | `NOT NULL` | `'[]'::jsonb` | Ordered array of audit transition records. |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL` | `NOW()` | Submission timestamp. |
| `updated_at` | `TIMESTAMPTZ` | `NOT NULL` | `NOW()` | Last mutation timestamp. |
| `claimed_at` | `TIMESTAMPTZ` | `NULL` | `NULL` | When operator claimed for verification. |
| `verified_at` | `TIMESTAMPTZ` | `NULL` | `NULL` | When availability confirmed on CGV. |
| `payment_requested_at` | `TIMESTAMPTZ` | `NULL` | `NULL` | When operator requested customer payment. |
| `payment_confirmed_at` | `TIMESTAMPTZ` | `NULL` | `NULL` | When operator verified customer payment received. |
| `fulfilled_at` | `TIMESTAMPTZ` | `NULL` | `NULL` | When CGV booking code entered & fulfilled. |
| `closed_at` | `TIMESTAMPTZ` | `NULL` | `NULL` | When terminal state reached. |

---

## 3. TABLE CONSTRAINTS & REVISED CHECKS

### 3.1 Check Constraints
1. **Non-negative Totals:**
   ```sql
   CONSTRAINT ck_booking_requests_agreed_cgv_nonneg 
     CHECK (agreed_cgv_original_total_vnd >= 0),
   CONSTRAINT ck_booking_requests_agreed_selling_nonneg 
     CHECK (agreed_operator_selling_total_vnd >= 0)
   ```
2. **Revised Valid 9-State Enum:**
   ```sql
   CONSTRAINT ck_booking_requests_status_valid 
     CHECK (request_status IN (
       'PENDING_REVIEW',
       'UNDER_VERIFICATION',
       'AVAILABILITY_CONFIRMED',
       'AWAITING_CUSTOMER_PAYMENT',
       'FULFILLED',
       'REJECTED_UNAVAILABLE',
       'REJECTED_PRICE_CHANGED',
       'CANCELLED_CUSTOMER',
       'CANCELLED_OPERATOR'
     ))
   ```
3. **Mandatory Expanded Fulfillment Evidence & Fulfilling Operator:**
   ```sql
   CONSTRAINT ck_booking_requests_fulfilled_has_evidence 
     CHECK (
       request_status != 'FULFILLED' OR (
         cgv_booking_ref IS NOT NULL AND LENGTH(TRIM(cgv_booking_ref)) >= 5
         AND cgv_purchase_at IS NOT NULL
         AND fulfilling_operator_id IS NOT NULL AND LENGTH(TRIM(fulfilling_operator_id)) >= 3
         AND ticket_delivery_at IS NOT NULL
         AND ticket_delivery_method IN ('ZALO', 'SMS', 'EMAIL', 'DIRECT_DOWNLOAD', 'PHONE_CALL')
       )
     )
   ```
4. **Mandatory Cancellation Reason on Rejection/Cancellation:**
   ```sql
   CONSTRAINT ck_booking_requests_closed_has_reason
     CHECK (
       request_status NOT IN ('REJECTED_UNAVAILABLE', 'REJECTED_PRICE_CHANGED', 'CANCELLED_CUSTOMER', 'CANCELLED_OPERATOR')
       OR cancellation_reason_code IS NOT NULL
     ),
   CONSTRAINT ck_booking_requests_reason_code_valid
     CHECK (
       cancellation_reason_code IS NULL
       OR cancellation_reason_code IN (
         'CUSTOMER_WITHDRAWAL',
         'SEATS_UNAVAILABLE_CGV',
         'CGV_PRICE_DISCREPANCY',
         'CUSTOMER_UNREACHABLE',
         'PAYMENT_UNVERIFIED',
         'OPERATOR_SLA_TIMEOUT'
       )
     )
   ```

---

## 4. DATABASE TRIGGERS

### 4.1 Agreed Breakdown Mathematical Integrity Trigger
PostgreSQL function `fn_validate_booking_request_agreed_breakdown()` runs `BEFORE INSERT OR UPDATE` to enforce:
1. Sum of `operator_unit_price` in ordinary seats + sum of `operator_pair_price` in Sweet Box pairs equals `agreed_operator_selling_total_vnd`.
2. Sum of `cgv_unit_price` in ordinary seats + sum of `cgv_pair_price` in Sweet Box pairs equals `agreed_cgv_original_total_vnd`.
3. Every Sweet Box pair contains **exactly 2 seat IDs** and **exactly 2 seat labels**, and carries a single indivisible pair price.

### 4.2 Terminal Guard Trigger
```sql
CREATE OR REPLACE FUNCTION fn_validate_booking_request_terminal_guard()
RETURNS TRIGGER AS $$
BEGIN
    IF OLD.request_status IN (
        'FULFILLED', 
        'REJECTED_UNAVAILABLE', 
        'REJECTED_PRICE_CHANGED', 
        'CANCELLED_CUSTOMER', 
        'CANCELLED_OPERATOR'
    ) THEN
        RAISE EXCEPTION 'Cannot modify booking request %: terminal state % is permanently locked.',
            OLD.id, OLD.request_status
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER trg_validate_booking_request_terminal_guard
BEFORE UPDATE ON booking_requests
FOR EACH ROW
EXECUTE FUNCTION fn_validate_booking_request_terminal_guard();
```

---

## 5. EPHEMERAL IDEMPOTENCY REPLAY TABLE (`idempotency_records`)

### 5.1 Replay Security, Fingerprint Binding & Encryption at Rest
To guarantee response replay on client disconnects without storing plaintext raw capability secrets:

```sql
CREATE TABLE idempotency_records (
    idempotency_key VARCHAR(128) PRIMARY KEY,
    request_fingerprint VARCHAR(64) NOT NULL,
    quote_id UUID NOT NULL,
    quote_token_hash VARCHAR(64) NOT NULL,
    payload_hash VARCHAR(64) NOT NULL,
    response_status_code INTEGER NOT NULL,
    encrypted_response_payload BYTEA NOT NULL,
    nonce BYTEA NOT NULL,
    auth_tag BYTEA NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    expires_at TIMESTAMPTZ NOT NULL DEFAULT (NOW() + INTERVAL '15 minutes')
);

CREATE INDEX ix_idempotency_records_fingerprint ON idempotency_records (request_fingerprint);
CREATE INDEX ix_idempotency_records_expires_at ON idempotency_records (expires_at);
```

### 5.2 Cryptographic Fingerprint Composition
The request fingerprint binds all security contexts together:
```text
request_fingerprint = SHA256(
    "POST" + ":" +
    "/api/v1/booking-requests" + ":" +
    quote_id + ":" +
    SHA256(x_quote_token) + ":" +
    SHA256(request_body_bytes)
)
```
- **Isolation Guarantee:** If an attacker or a different customer uses the same `Idempotency-Key` but a different quote ID, different quote token, or different payload, the `request_fingerprint` will not match. The request is rejected with `HTTP 409 Conflict: IDEMPOTENCY_FINGERPRINT_MISMATCH`.
- **Encryption at Rest:** `encrypted_response_payload` is encrypted using AES-256-GCM. The encryption key is derived from the server's internal secret (`IDEMPOTENCY_ENCRYPTION_KEY` / `Settings.ASSET_CAPABILITY_SECRET`). The raw `customer_access_secret` is never stored in plaintext. Decryption occurs only in memory when an authorized replay with a matching fingerprint is verified.
- **Concurrent Request Handling:** When a request is actively being processed, an advisory row lock (`SELECT FOR UPDATE`) prevents race conditions. A concurrent request with the identical key either waits for completion or receives `HTTP 409 Conflict: REQUEST_IN_PROGRESS` with header `Retry-After: 1`.

---

## 6. PROPOSED ALEMBIC MIGRATION OUTLINE (`0008_create_booking_requests_table.py`)

### Forward DDL (`upgrade`)
1. Create table `booking_requests` with all columns, check constraints, foreign keys, and unique constraint on `booking_quote_id`.
2. Create table `idempotency_records` with AES-256-GCM encrypted payload columns, fingerprint, and indexes on `request_fingerprint` and `expires_at`.
3. Create indexes on `booking_requests`:
   - `ix_booking_requests_token_hash` (`customer_token_hash`)
   - `ix_booking_requests_status_created` (`request_status`, `created_at DESC`)
   - `ix_booking_requests_customer_phone` (`customer_phone`)
   - `ix_booking_requests_operator_status` (`assigned_operator_id`, `request_status`)
   - `ix_booking_requests_fulfilling_operator` (`fulfilling_operator_id`)
4. Create functions and triggers `fn_validate_booking_request_agreed_breakdown` and `fn_validate_booking_request_terminal_guard`.

### Safe Rollback (`downgrade`)
1. Abort downgrade if `SELECT COUNT(*) FROM booking_requests` > 0.
2. Drop triggers and functions.
3. Drop tables `idempotency_records` and `booking_requests`.
