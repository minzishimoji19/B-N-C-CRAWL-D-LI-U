# SPRINT 3.3 — BOOKING REQUEST SERVICE IMPLEMENTATION REPORT

**Project:** CGV 3D Booking Assistance Platform (`cgv-mcp`)  
**Sprint:** 3.3  
**Phase:** Booking Request Workflow — Backend Domain Services & Persistence  
**Status:** `COMPLETED`  
**Date:** 2026-11-27

---

## 1. EXECUTIVE SUMMARY

Sprint 3.3 delivers the complete backend domain service layer, state machine, structured append-only audit trail, cryptographic idempotency engine, operator business operations, and a safe forward-compatible schema alignment migration (`0009`) extending the Sprint 3.2 database foundation.

All non-negotiable domain invariants are strictly preserved:
- **Unified Atomic Quote Acceptance:** Accepting an `OFFERED` quote and creating a `PENDING_REVIEW` `BookingRequestRecord` execute inside a single PostgreSQL transaction under `SELECT ... FOR UPDATE`.
- **Immutable Agreed Pricing:** `agreed_cgv_original_total_vnd`, `agreed_operator_selling_total_vnd`, `agreed_comparison_status`, and `agreed_breakdown_json` (including indivisible Sweet Box pair pricing) are frozen at creation and never recalculated or overwritten during verification, payment, or price-change rejection.
- **Zero Automated Reservation or Purchase:** Confirmed across all 107 Python files in `src/app/` — zero calls or references to `add_tickets` or `book_order_by_compound`.

---

## 2. SPRINT 3.2 READINESS AUDIT & DATABASE CHANGES (MIGRATION `0009`)

### 2.1 Pre-Implementation Inspection Findings
During mandatory Section 2.2 inspection of `0008_create_booking_requests_table.py` and `src/app/db/models/booking_request.py` against the four canonical Sprint 3.1 specifications and Sprint 3.3 requirements, the following gaps were identified:
1. Missing `payment_requested_at` (`TIMESTAMPTZ NULL`) needed to anchor the 15-minute Payment SLA (`Sprint 3.3 §8`) and populate API Contract §3.2/§4.2 responses.
2. Missing `fulfilled_at` (`TIMESTAMPTZ NULL`) stamped upon `COMPLETE_FULFILLMENT` (`Sprint 3.1 State Machine §4`, `Data Model §2.1`).
3. Missing `cancellation_reason_code` (`VARCHAR(64) NULL`) for the 6 standardized reason codes (`CUSTOMER_WITHDRAWAL`, `SEATS_UNAVAILABLE_CGV`, `CGV_PRICE_DISCREPANCY`, `CUSTOMER_UNREACHABLE`, `PAYMENT_UNVERIFIED`, `OPERATOR_SLA_TIMEOUT`).
4. Missing `delivery_evidence_ref` (`VARCHAR(255) NULL`) and `payment_evidence_ref` (`VARCHAR(255) NULL`) (`Sprint 3.3 §5.3`).
5. Missing `agreed_comparison_status` (`VARCHAR(32) NULL`) and lookup indexes on `customer_phone`, `fulfilling_operator_id`, and `(endpoint, idempotency_key)`.

### 2.2 Forward Migration `0009_align_booking_requests_sprint3_3_fields.py`
Without rewriting any historical migration (`0001`–`0008`) or resetting existing development data (`14` existing `booking_requests` rows and `7` `idempotency_records` rows preserved intact), forward migration `0009` adds:
- Columns on `booking_requests`: `agreed_comparison_status`, `cancellation_reason_code`, `payment_evidence_ref`, `delivery_evidence_ref`, `payment_requested_at`, `fulfilled_at`.
- Check constraints: `ck_booking_requests_agreed_comparison_valid`, `ck_booking_requests_reason_code_valid`.
- Indexes: `ix_booking_requests_customer_phone`, `ix_booking_requests_fulfilling_operator`, `ix_idempotency_records_endpoint_key`.
- Destructive downgrade guard: Refuses downgrade if `SELECT count(*) FROM booking_requests > 0`.

---

## 3. FILES CREATED AND MODIFIED

### Created
- `alembic/versions/0009_align_booking_requests_sprint3_3_fields.py` — Forward schema alignment migration.
- `src/app/services/booking_requests/__init__.py` — Service package exports.
- `src/app/services/booking_requests/exceptions.py` — Domain exception hierarchy with canonical machine-readable error codes.
- `src/app/services/booking_requests/repository.py` — `BookingRequestRepository` (CRUD, `FOR UPDATE` row locking, SLA overdue SQL filtering, search, pagination, and 64-bit PostgreSQL advisory locks).
- `src/app/services/booking_requests/audit_service.py` — `BookingRequestAuditService` (append-only lifecycle event builder).
- `src/app/services/booking_requests/state_machine.py` — `BookingRequestStateMachineService` (9-state transition rules, guards, operator attribution checks, and 4-stage SLA engine).
- `src/app/services/booking_requests/idempotency_service.py` — `BookingRequestIdempotencyService` (canonical JSON fingerprinting, HKDF-SHA256 + AES-256-GCM replay encryption, TTL enforcement).
- `src/app/services/booking_requests/service.py` — `BookingRequestService` (customer atomic creation, capability/quote token retrieval, pre-payment cancellation).
- `src/app/services/booking_requests/operator_service.py` — `BookingRequestOperatorService` (admin listing with PII masking, detail view, concurrency-safe transitions).
- `src/app/api/routes/booking_requests.py` — Customer REST API endpoints.
- `src/app/api/routes/admin_booking_requests.py` — Operator Admin REST API endpoints.
- `tests/test_sprint3_3_booking_request_unit.py` — 30 unit tests.
- `tests/test_sprint3_3_booking_request_api.py` — 7 end-to-end workflow, security, and concurrency integration test suites.

### Modified
- `src/app/db/models/booking_request.py` — Added Sprint 3.3 columns, check constraints, and indexes to `BookingRequestRecord` and `IdempotencyRecord`.
- `src/app/schemas/booking_request.py` — Added request/response Pydantic DTOs, enums, Vietnamese phone/email validators, Luhn PAN/CVV detector, and PII masking functions.
- `src/app/api/dependencies.py` — Added `get_booking_request_service` and `get_booking_request_operator_service`.
- `src/app/api/errors.py` — Registered deterministic HTTP 403/404/409/422 exception handlers for all Booking Request domain errors.
- `src/app/api/router.py` — Registered `/booking-requests` and `/admin/booking-requests` routers.
- `src/app/api/routes/quotes.py` — Marked `POST /api/v1/quotes/{quote_id}/accept` `deprecated=True` with `Deprecation` and `Link` headers while preserving Sprint 2.6/2.7 compatibility.

---

## 4. SERVICE ARCHITECTURE DETAILS

### 4.1 `BookingRequestService`
- Locks `BookingQuoteRecord` with `SELECT ... FOR UPDATE`.
- Verifies `X-Quote-Token` via constant-time `verify_token_hash`, checks `quote_status == "OFFERED"`, checks `expires_at`, and checks `expected_quote_version_id`.
- Validates `QuoteBreakdownSchema` arithmetic for ordinary seats and indivisible Sweet Box pairs, freezes a deep copy into `agreed_breakdown_json`, transitions quote to `ACCEPTED`, issues a 256-bit `cbr_sec_...` secret (storing only its SHA-256 hash), computes `claim_deadline_at`, records `REQUEST_CREATED`, and writes the AES-256-GCM encrypted idempotency record in the same transaction.
- Enforces strict DTO separation: `CustomerBookingRequestDTO` structurally omits `operator_internal_notes`, `audit_trail`, operator IDs, payment/delivery internal refs, and secret hashes.

### 4.2 `BookingRequestStateMachineService`
- Centralizes all 9 states (`PENDING_REVIEW`, `UNDER_VERIFICATION`, `AVAILABILITY_CONFIRMED`, `AWAITING_CUSTOMER_PAYMENT`, `FULFILLED`, `REJECTED_UNAVAILABLE`, `REJECTED_PRICE_CHANGED`, `CANCELLED_CUSTOMER`, `CANCELLED_OPERATOR`) and 9 operator actions (`CLAIM`, `START_VERIFICATION`, `CONFIRM_AVAILABILITY`, `REQUEST_PAYMENT`, `CONFIRM_PAYMENT`, `COMPLETE_FULFILLMENT`, `REJECT_UNAVAILABLE`, `REJECT_PRICE_CHANGED`, `CANCEL_OPERATOR`).
- Distinguishes `assigned_operator_id` (claiming/verifying operator) from `fulfilling_operator_id` (ticket-purchasing operator), while enforcing `fulfilling_operator_id == X-Operator-Id` during `COMPLETE_FULFILLMENT`.
- Evaluates Claim (10m), Verification (5m), Payment (15m), and Fulfillment (10m) SLAs dynamically from configurable `Settings`.

### 4.3 `BookingRequestAuditService`
- Append-only JSONB array construction capturing `booking_request_id`, `version_id`, `old_state`, `new_state`, `action`, `actor_type`, `operator_id`, ISO-8601 UTC `timestamp`, `reason_code`, notes, and structured `evidence` without ever accepting or storing raw tokens.

### 4.4 `BookingRequestIdempotencyService`
- **Chosen Canonicalization Method:** Validated Pydantic payload dictionary serialized via `canonical_json_dumps` (`json.dumps(..., sort_keys=True, separators=(',', ':'), ensure_ascii=True).encode('utf-8')`). Semantically identical JSON payloads with reordered keys or varying whitespace produce identical SHA-256 digests, whereas any field modification changes the fingerprint.
- **Composite Fingerprint:** `SHA256("POST:/api/v1/booking-requests:" + quote_id + ":" + SHA256(x_quote_token) + ":" + SHA256(canonical_payload_bytes))`.
- **Encryption at Rest:** Per-record 16-byte random salt + HKDF-SHA256 key derivation + 12-byte random nonce + AES-256-GCM authenticated encryption (`ciphertext` + 16-byte `auth_tag`). Expired records (`expires_at < now`) have their ciphertext purged from PostgreSQL before returning `409 IDEMPOTENCY_KEY_EXPIRED`.

### 4.5 `BookingRequestOperatorService`
- Paginated listing with status filter, multi-stage SQL `is_overdue` filter, multi-column search, sorting, and server-side PII masking (`0912***678`, `mi***@example.com`).
- Concurrency-safe `update_request_status` under `SELECT ... FOR UPDATE` and `expected_version_id` verification.
