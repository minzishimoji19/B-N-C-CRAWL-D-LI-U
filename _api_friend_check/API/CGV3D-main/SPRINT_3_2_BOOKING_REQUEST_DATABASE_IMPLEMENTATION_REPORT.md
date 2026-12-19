# SPRINT 3.2 — BOOKING REQUEST DATABASE & DOMAIN IMPLEMENTATION REPORT

**Project:** CGV 3D Booking Assistance Platform  
**Sprint:** 3.2  
**Phase:** Sprint 3 — Booking Request Workflow  
**Deliverable:** Database Schema, Domain Models, Constraints, Triggers, Cryptography & Alembic Migration  
**Status:** `COMPLETED`  
**Date:** 2026-11-26  
**Implementation Mode:** Backend database and domain persistence only. Strictly NO API routes, NO frontend UI, NO automated CGV booking or payment.

---

## 1. EXECUTIVE SUMMARY

Sprint 3.2 has been successfully implemented and verified in strict accordance with the approved Sprint 3.1 canonical architecture specifications (`SPRINT_3_1_BOOKING_REQUEST_DOMAIN_DESIGN.md`, `SPRINT_3_1_BOOKING_REQUEST_STATE_MACHINE.md`, `SPRINT_3_1_BOOKING_REQUEST_API_CONTRACT.md`, `SPRINT_3_1_BOOKING_REQUEST_DATA_MODEL.md`, and `SPRINT_3_1_FINAL_CROSS_DOCUMENT_CONSISTENCY_AUDIT.md`).

All core objectives were met without regressions across existing project suites:
1. **Database Schema & Migration:** Created and applied Alembic migration `0008_create_booking_requests_table.py` establishing `booking_requests` and `idempotency_records` tables.
2. **PostgreSQL Triggers:** Implemented and activated `fn_validate_booking_request_agreed_breakdown()` (mathematical price and Sweet Box pair consistency) and `fn_validate_booking_request_terminal_guard()` (immutability of terminal states).
3. **Database Constraints:** Enforced relational integrity (1-to-1 unique foreign key on `booking_quote_id`), enum state validation, non-negative monetary values, fulfillment evidence completeness, operator attribution on claim, payment confirmation sequencing, and terminal `closed_at` guards.
4. **Cryptographic & Idempotency Subsystem:** Implemented `src/app/core/crypto.py` featuring HKDF-SHA256 key derivation, AES-256-GCM authenticated payload encryption/decryption, deterministic canonical JSON serialization, constant-time token verification, and composite request fingerprint isolation.
5. **Domain ORM Models:** Implemented `BookingRequestRecord` and `IdempotencyRecord` in `src/app/db/models/booking_request.py`, updated `BookingQuoteRecord` and `CGVSourceSnapshotRecord` with bidirectional relationships, and defined domain enums in `src/app/schemas/booking_request.py`.
6. **Full Test Verification:** 26 new unit and database integration tests in `tests/test_sprint3_2_booking_request_db.py` passed with 100% success. Full project regression suite verified: **292 passed, 2 skipped (opt-in live CGV tests), 0 failed** across all 294 collected tests.

---

## 2. CANONICAL INVARIANTS PRESERVED

| Invariant | Implementation Mechanism | Status |
| :--- | :--- | :--- |
| **Zero Automated CGV Purchases** | Database schema stores `cgv_booking_ref` manually provided by human operator. No automated external purchasing code exists. | Enforced |
| **Zero Seat Locking** | No automated CGV seat holds. Customer requests represent intent to book based on agreed quote. | Enforced |
| **Manual Verification Gate** | `UNDER_VERIFICATION` state requires operator assignment (`assigned_operator_id`) before availability can be confirmed. | Enforced |
| **Sweet Box Pair Semantics** | Triggers enforce `couple_code` and exactly 2 `seat_identities` per pair; original and selling prices validated at pair level without per-seat division. | Enforced |
| **Immutable Agreed Pricing** | `agreed_cgv_original_total_vnd`, `agreed_operator_selling_total_vnd`, and `agreed_breakdown_json` captured from accepted quote; triggers enforce exact mathematical equality. | Enforced |
| **Terminal State Immutability** | PostgreSQL trigger `trg_validate_booking_request_terminal_guard` rejects any `UPDATE` on records in `FULFILLED`, `REJECTED_*`, or `CANCELLED_*` states. | Enforced |
| **Idempotency Isolation** | Composite request fingerprint binds `method:endpoint:quote_id:quote_token_hash:payload_hash`, preventing cross-customer replay or IDOR token harvesting. | Enforced |

---

## 3. IMPLEMENTED COMPONENTS & SOURCE CODE

### 3.1. Application Configuration (`src/app/core/config.py`)
Configured operational SLA thresholds and idempotency settings:
- `CLAIM_SLA_MINUTES: int = 10`
- `VERIFICATION_SLA_MINUTES: int = 5`
- `PAYMENT_SLA_MINUTES: int = 15`
- `FULFILLMENT_SLA_MINUTES: int = 10`
- `IDEMPOTENCY_TTL_MINUTES: int = 15`
- `IDEMPOTENCY_ENCRYPTION_KEY: str = ""`
- `APPROVED_OPERATOR_IDS: str = "op_minh_01,op_linh_hn,op_tuan_sg,op_admin_lead,ADMIN_API_CLIENT"`
- Helper property `approved_operator_ids_list: list[str]`

### 3.2. Cryptographic Subsystem (`src/app/core/crypto.py`)
High-assurance cryptographic utilities using `cryptography`:
- `derive_encryption_key(secret, salt, info, length=32) -> bytes`: HKDF-SHA256 key derivation.
- `encrypt_payload_aes_gcm(plaintext, key) -> tuple[bytes, bytes, bytes]`: AES-256-GCM encryption producing 12-byte random nonce, ciphertext, and 16-byte authentication tag.
- `decrypt_payload_aes_gcm(ciphertext, nonce, auth_tag, key) -> bytes`: Authenticated AES-GCM decryption; raises `InvalidTag` upon tampering or wrong key.
- `canonical_json_dumps(data) -> bytes`: Deterministic JSON serialization (`sort_keys=True`, compact separators).
- `compute_request_fingerprint(method, endpoint, quote_id, quote_token_hash, payload_bytes) -> str`: Composite SHA-256 digest binding request context.
- `generate_secure_token(prefix, nbytes=32) -> str`: High-entropy URL-safe token generator.
- `hash_token(token) -> str` & `verify_token_hash(token, expected_hash) -> bool`: Constant-time verification via `secrets.compare_digest`.

### 3.3. Domain Enums (`src/app/schemas/booking_request.py`)
- `BookingRequestStatus`: `PENDING_REVIEW`, `UNDER_VERIFICATION`, `AVAILABILITY_CONFIRMED`, `AWAITING_CUSTOMER_PAYMENT`, `FULFILLED`, `REJECTED_UNAVAILABLE`, `REJECTED_PRICE_CHANGED`, `CANCELLED_CUSTOMER`, `CANCELLED_OPERATOR`.
- `TicketDeliveryMethod`: `ZALO`, `SMS`, `EMAIL`, `DIRECT_DOWNLOAD`, `PHONE_CALL`.
- `TERMINAL_BOOKING_REQUEST_STATES` & `TERMINAL_BOOKING_REQUEST_STATUS_STRINGS`.

### 3.4. SQLAlchemy ORM Models (`src/app/db/models/booking_request.py`)
- **`BookingRequestRecord` (`booking_requests`)**:
  - Primary Key: `id` (UUID).
  - Foreign Keys: `booking_quote_id` (UUID, Unique, RESTRICT), `source_snapshot_id` (UUID, RESTRICT).
  - Customer Credentials: `customer_request_secret_hash` (VARCHAR(64)), `customer_access_secret_hash` (VARCHAR(64)).
  - Financial Fields: `agreed_cgv_original_total_vnd` (BigInteger), `agreed_operator_selling_total_vnd` (BigInteger), `agreed_breakdown_json` (JSONB).
  - Operator Attribution: `assigned_operator_id` (VARCHAR(64), nullable), `fulfilling_operator_id` (VARCHAR(64), nullable).
  - SLA & Milestone Timestamps: `claim_deadline_at`, `verification_deadline_at`, `payment_deadline_at`, `fulfillment_deadline_at`, `claimed_at`, `verification_started_at`, `availability_confirmed_at`, `payment_confirmed_at`, `cgv_purchase_at`, `ticket_delivery_at`, `closed_at`.
  - Notes: `operator_internal_notes` (Text, private), `operator_public_notes` (Text, visible to customer).
  - Check Constraints:
    - `ck_booking_requests_status_valid`: Status within 9 canonical states.
    - `ck_booking_requests_agreed_cgv_nonneg`: Original total >= 0.
    - `ck_booking_requests_agreed_selling_nonneg`: Selling total >= 0.
    - `ck_booking_requests_ticket_delivery_method_valid`: Delivery method in allowed channels.
    - `ck_booking_requests_fulfilled_has_evidence`: FULFILLED requires `cgv_booking_ref`, `cgv_purchase_at`, `fulfilling_operator_id`, `ticket_delivery_at`, and `ticket_delivery_method`.
    - `ck_booking_requests_claimed_has_operator`: `claimed_at` requires `assigned_operator_id`.
    - `ck_booking_requests_payment_confirmed`: `payment_confirmed_at` requires `availability_confirmed_at`.
    - `ck_booking_requests_closed_terminal`: `closed_at` only allowed on terminal states.
- **`IdempotencyRecord` (`idempotency_records`)**:
  - `request_fingerprint` (VARCHAR(64), Unique).
  - `idempotency_key` (VARCHAR(128)), `endpoint` (VARCHAR(255)).
  - `booking_quote_id` (UUID, CASCADE), `booking_request_id` (UUID, SET NULL).
  - `response_status_code` (Integer).
  - `encrypted_response_payload` (BYTEA), `encryption_nonce` (BYTEA, 12 bytes), `auth_tag` (BYTEA, 16 bytes), `key_derivation_salt` (BYTEA).
  - `created_at`, `expires_at` (DateTime with timezone).

### 3.5. Model Relationships Updated
- `BookingQuoteRecord.booking_request`: 1-to-1 relationship with `BookingRequestRecord` (`uselist=False`, `passive_deletes=True`).
- `CGVSourceSnapshotRecord.booking_requests`: 1-to-many relationship with `BookingRequestRecord` (`passive_deletes=True`).

### 3.6. Alembic Migration `0008_create_booking_requests_table.py`
- Upgrades `0007_decouple_pricing_and_add_booking_quotes` to `0008_create_booking_requests_table`.
- Creates `booking_requests` and `idempotency_records` tables with full indexes and foreign keys.
- Creates PL/pgSQL function `fn_validate_booking_request_agreed_breakdown()` and trigger `trg_validate_booking_request_agreed_breakdown`.
- Creates PL/pgSQL function `fn_validate_booking_request_terminal_guard()` and trigger `trg_validate_booking_request_terminal_guard`.
- Downgrade Safety Guard: Pre-execution guard checks `SELECT count(*) FROM booking_requests`. If count > 0, raises `RuntimeError` preventing destructive data loss.

---

## 4. VERIFICATION AUDIT & TEST RESULTS

### 4.1. Sprint 3.2 Targeted Test Suite (`tests/test_sprint3_2_booking_request_db.py`)
All 26 test cases passed:

| Test Case | Scope | Result |
| :--- | :--- | :---: |
| `test_hkdf_key_derivation` | HKDF determinism, salt sensitivity, 32-byte key length | **PASSED** |
| `test_aes_gcm_encrypt_decrypt_roundtrip` | Nonce (12B), tag (16B), plaintext roundtrip | **PASSED** |
| `test_aes_gcm_tampered_ciphertext_fails` | Rejection of 1-bit tampered ciphertext (`InvalidTag`) | **PASSED** |
| `test_aes_gcm_tampered_auth_tag_fails` | Rejection of tampered tag (`InvalidTag`) | **PASSED** |
| `test_aes_gcm_wrong_key_fails` | Rejection of decryption with incorrect key (`InvalidTag`) | **PASSED** |
| `test_aes_gcm_invalid_key_or_nonce_length` | Length validation on keys and nonces | **PASSED** |
| `test_canonical_json_dumps` | Order-independent compact UTF-8 JSON serialization | **PASSED** |
| `test_compute_request_fingerprint_isolation` | Fingerprint sensitivity to method, endpoint, quote, token, body | **PASSED** |
| `test_secure_token_generation_and_verification` | Entropy, prefix format, constant-time verification | **PASSED** |
| `test_booking_request_create_valid` | Full insert and bidirectional ORM relationship loading | **PASSED** |
| `test_booking_request_unique_quote_constraint` | 1-to-1 unique quote binding rejection on second request | **PASSED** |
| `test_booking_request_status_check_constraint` | Check constraint rejection of non-canonical status | **PASSED** |
| `test_booking_request_fulfilled_evidence_constraint` | FULFILLED requires all 5 fulfillment evidence fields | **PASSED** |
| `test_booking_request_claimed_operator_constraint` | Claimed timestamp without operator rejected | **PASSED** |
| `test_booking_request_payment_confirmed_constraint` | Payment confirmed before availability confirmed rejected | **PASSED** |
| `test_trigger_agreed_breakdown_selling_mismatch_fails` | Trigger rejects breakdown when sum != agreed selling total | **PASSED** |
| `test_trigger_agreed_breakdown_sweetbox_pair_count_fails` | Trigger rejects Sweet Box pair without exactly 2 seats | **PASSED** |
| `test_trigger_terminal_guard_rejects_mutation[FULFILLED]` | Trigger blocks updates to fulfilled booking request | **PASSED** |
| `test_trigger_terminal_guard_rejects_mutation[REJECTED_UNAVAILABLE]` | Trigger blocks updates to rejected unavailable request | **PASSED** |
| `test_trigger_terminal_guard_rejects_mutation[REJECTED_PRICE_CHANGED]` | Trigger blocks updates to rejected price changed request | **PASSED** |
| `test_trigger_terminal_guard_rejects_mutation[CANCELLED_CUSTOMER]` | Trigger blocks updates to customer cancelled request | **PASSED** |
| `test_trigger_terminal_guard_rejects_mutation[CANCELLED_OPERATOR]` | Trigger blocks updates to operator cancelled request | **PASSED** |
| `test_trigger_terminal_guard_allows_active_mutation` | Non-terminal active updates (claims, transitions) permitted | **PASSED** |
| `test_idempotency_record_persistence_and_crypto` | Database persistence, salt storage, encrypted roundtrip | **PASSED** |
| `test_idempotency_duplicate_fingerprint_rejected` | Unique constraint rejects identical request fingerprints | **PASSED** |
| `test_migration_0008_downgrade_guard` | Downgrade guard refuses downgrade when data exists; succeeds when clean | **PASSED** |

### 4.2. Full Regression Suite Run
Execution output from root `cgv-mcp`:
```
============================= test session starts =============================
platform win32 -- Python 3.13.18, pytest-9.2.0, pluggy-1.7.0
rootdir: C:\Users\anhsp\OneDrive\Desktop\ĐẶT VÉ 3D\cgv-mcp
configfile: pyproject.toml
testpaths: tests
plugins: anyio-4.8.0, asyncio-1.5.0
collected 294 items

tests\test_api_v1_3d_viewer.py ...                                       [  1%]
tests\test_api_v1_admin_room_mappings.py .                               [  1%]
tests\test_api_v1_catalog_and_snapshots.py .......                       [  3%]
tests\test_api_v1_room_assets.py .....                                   [  5%]
tests\test_asset_storage_local.py ......................                 [ 12%]
tests\test_cgv_integration.py ...........s                               [ 17%]
tests\test_cgv_normalizer.py ..........                                  [ 20%]
tests\test_database.py ........                                          [ 23%]
tests\test_foundation.py ......                                          [ 25%]
tests\test_glb_validator.py ...........................                  [ 34%]
tests\test_historical_asset_authorization_audit.py .                     [ 34%]
tests\test_multi_cinema_verification.py ..................s              [ 41%]
tests\test_pricing_service.py ..............                             [ 45%]
tests\test_provenance_and_timestamps.py ....                             [ 47%]
tests\test_room_asset_service.py ............                            [ 51%]
tests\test_room_label_normalization.py ................................. [ 62%]
...........                                                              [ 66%]
tests\test_room_mapping_schema_and_repository.py .....                   [ 68%]
tests\test_room_registry_schema.py .........                             [ 71%]
tests\test_room_registry_unit.py .................                       [ 76%]
tests\test_room_repositories.py .                                        [ 77%]
tests\test_room_resolution.py ..                                         [ 77%]
tests\test_room_services.py ..                                           [ 78%]
tests\test_room_snapshot_integration.py .                                [ 78%]
tests\test_schedule_bridge_and_cache.py ..............                   [ 83%]
tests\test_snapshot_publication_concurrency.py .                         [ 84%]
tests\test_snapshot_repository.py .                                      [ 84%]
tests\test_snapshot_schedule_integration.py ..                           [ 85%]
tests\test_snapshot_service.py .....                                     [ 86%]
tests\test_sprint2_6_pricing_and_quotes.py .....                         [ 88%]
tests\test_sprint2_7_admin_quotes.py .                                   [ 88%]
tests\test_sprint3_2_booking_request_db.py ..........................    [ 97%]
tests\test_viewer_audit_and_hardening.py .......                         [100%]

================= 292 passed, 2 skipped, 1 warning in 52.82s ==================
```

---

## 5. OUT-OF-SCOPE CONFIRMATION

In accordance with strict Sprint 3.2 instructions:
- **No API routes** have been implemented under `/api/v1/booking-requests`.
- **No frontend or UI dashboard** components were modified or created.
- **No state transition service** orchestration was introduced (reserved for Sprint 3.3).
- **No payment gateway** integration was added.
- **No automated CGV ticket purchasing** routines were introduced.

---

## 6. SPRINT STATUS

**Final Status:** `COMPLETED`  
The Booking Request database schema, domain models, cryptographic isolation, check constraints, PostgreSQL triggers, and Alembic migration are verified, operational, and ready for Sprint 3.3 (Service & API Implementation).
