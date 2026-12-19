# SPRINT 3.3 — SECURITY AND CONCURRENCY AUDIT

**Project:** CGV 3D Booking Assistance Platform (`cgv-mcp`)  
**Sprint:** 3.3  
**Date:** 2026-11-27  
**Audit Verdict:** `PASS`

---

## 1. CRYPTOGRAPHIC & ACCESS CONTROL AUDIT

| Security Control | Implementation | Verification Evidence |
| :--- | :--- | :--- |
| **Customer Secret Entropy & Hashing** | `cbr_sec_` + `secrets.token_urlsafe(32)` (256-bit entropy). Only `SHA-256` hex digest (`customer_access_secret_hash`) stored in `booking_requests`. | `test_audit_service_and_secret_generation`, `test_flow_a_complete_fulfillment_workflow` |
| **Constant-Time Secret Comparison** | `secrets.compare_digest` / `hmac.compare_digest` used for `X-Quote-Token`, `X-Booking-Request-Token`, `X-Admin-Api-Key`, and idempotency fingerprint comparison. | `src/app/core/crypto.py`, `src/app/api/dependencies.py`, `idempotency_service.py` |
| **Encrypted Idempotency Replay at Rest** | Response JSON encrypted with AES-256-GCM (12-byte `os.urandom` nonce, 16-byte GCM tag) under per-record 16-byte salt + HKDF-SHA256 derived key. Verified that raw `cbr_sec_` bytes do not appear in `idempotency_records.encrypted_response_payload`. | `test_flow_e_idempotency_replay_mismatch_and_ttl_expiry` |
| **Post-TTL Secret Purge** | Retrying an expired `Idempotency-Key` (`now > expires_at`) deletes the `IdempotencyRecord` row in a committed transaction before returning `409 IDEMPOTENCY_KEY_EXPIRED`. | `test_flow_e_idempotency_replay_mismatch_and_ttl_expiry` |
| **Cross-Customer Replay / IDOR Defense** | Fingerprint binds `POST:/api/v1/booking-requests:{quote_id}:{SHA256(quote_token)}:{SHA256(canonical_body)}`. Reusing a key across customers, quotes, or altered payloads yields `409 IDEMPOTENCY_FINGERPRINT_MISMATCH`. Cross-customer `GET`/`POST /cancel` yields `403`. | `test_flow_e_...`, `test_flow_f_security_idor_and_atomic_rollback` |
| **Internal Note & Audit Shielding** | `CustomerBookingRequestDTO` does not define `operator_internal_notes`, `audit_trail`, `assigned_operator_id`, `fulfilling_operator_id`, or evidence refs; verified absent on serialized wire JSON. | `test_customer_dto_shields_internal_fields`, `test_flow_a_...`, live Uvicorn check |
| **Admin List PII Masking** | `GET /api/v1/admin/booking-requests` exposes `customer_phone_masked` (`0912***678`) and `customer_email_masked` (`mi***@example.com`); raw phone and email confirmed absent from response body. | `test_flow_a_complete_fulfillment_workflow` |
| **Operator Attribution Enforcement** | `X-Operator-Id` validated against `APPROVED_OPERATOR_IDS`. Claimed verification/payment actions restricted to `assigned_operator_id`. `COMPLETE_FULFILLMENT` enforces `fulfilling_operator_id == X-Operator-Id` (`403 OPERATOR_ATTRIBUTION_MISMATCH` on spoof attempt). | `test_operator_identity_whitelist_validation`, `test_flow_f_...` |
| **Payment Card / CVV Leakage Guard** | Luhn 13–19 digit PAN detector and `CVV/CVC` regex block accidental storage of payment card credentials in customer/operator notes and evidence refs (`422 SENSITIVE_PAYMENT_DATA_REJECTED`). | `test_sensitive_card_pan_and_cvv_rejected` |
| **Zero Automated CGV Checkout** | Static scan across all 107 Python files in `src/app/` confirmed zero occurrences of `add_tickets` or `book_order_by_compound`. | `runtime_verify_sprint3_3.py` |

---

## 2. CONCURRENCY & TRANSACTION SAFETY AUDIT (ALL 6 RACES)

All 6 required race conditions from Sprint 3.3 Section 7 were executed concurrently via `asyncio.gather` against live PostgreSQL in `test_all_six_concurrency_races`:

1. **Race 1 — Simultaneous Quote Acceptance (Different `Idempotency-Key`s):**
   - **Mechanism:** `SELECT ... FROM booking_quotes WHERE id = :id FOR UPDATE` + `UNIQUE (booking_quote_id)` on `booking_requests`.
   - **Verified Outcome:** Exactly one request returns `201 Created` and transitions quote to `ACCEPTED`; the concurrent contender wakes from the row lock, observes `quote_status == 'ACCEPTED'`, and returns `409 INVALID_QUOTE_STATE`.
2. **Race 2 — Simultaneous Operator Claim:**
   - **Mechanism:** `SELECT ... FROM booking_requests WHERE id = :id FOR UPDATE` + `expected_version_id` check + `assigned_operator_id IS NULL` guard.
   - **Verified Outcome:** One operator wins (`200 OK`, `version_id=2`); the second operator receives `409 REQUEST_CONCURRENCY_CONFLICT`.
3. **Race 3 — Customer Cancellation vs. Operator `CONFIRM_PAYMENT`:**
   - **Mechanism:** Both `cancel_request_for_customer` and `update_request_status` acquire `SELECT ... FOR UPDATE` on the `BookingRequestRecord` row.
   - **Verified Outcome:** Strictly serialized. If `CONFIRM_PAYMENT` commits first (`payment_confirmed_at` stamped), customer cancel receives `409 PAYMENT_ALREADY_CONFIRMED`. If customer cancel commits first (`CANCELLED_CUSTOMER`), `CONFIRM_PAYMENT` receives `409 TERMINAL_STATE_LOCKED` (backed by both application check and PostgreSQL trigger `trg_validate_booking_request_terminal_guard`).
4. **Race 4 — Conflicting Operator State Transitions:**
   - **Mechanism:** Row-level `FOR UPDATE` lock + `expected_version_id` check (`version_id` increments atomically on every mutation).
   - **Verified Outcome:** Exactly one transition (`200 OK`) commits; the conflicting transition receives `409`.
5. **Race 5 — Concurrent Duplicate Creation with Identical `Idempotency-Key`:**
   - **Mechanism:** Transaction-scoped 64-bit PostgreSQL advisory lock `SELECT pg_advisory_xact_lock(:hash64)` keyed on `SHA256("idemp:" + endpoint + ":" + idempotency_key)` under PostgreSQL `READ COMMITTED` isolation.
   - **Verified Outcome:** Request 1 creates the `BookingRequest` + encrypted `IdempotencyRecord` (`201 Created`) and commits; Request 2 wakes from `pg_advisory_xact_lock`, reads the committed `IdempotencyRecord`, verifies fingerprint match, decrypts the cached response, and returns `200 OK` (`X-Idempotent-Replay: true`) with the identical `request_id` and `customer_access_secret`. Confirmed `COUNT(*) == 1` in `booking_requests`.
6. **Race 6 — Repeated Concurrent `COMPLETE_FULFILLMENT`:**
   - **Mechanism:** `FOR UPDATE` row lock + application `TERMINAL_BOOKING_REQUEST_STATUS_STRINGS` check + PostgreSQL trigger `trg_validate_booking_request_terminal_guard` + check constraint `ck_booking_requests_fulfilled_has_evidence`.
   - **Verified Outcome:** First fulfillment commits (`200 OK`, `FULFILLED`); second receives `409 TERMINAL_STATE_LOCKED`.
