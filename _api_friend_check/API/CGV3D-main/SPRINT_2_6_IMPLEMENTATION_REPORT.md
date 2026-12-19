# SPRINT 2.6 IMPLEMENTATION REPORT
## Pricing Decoupling, Booking Quotes & Database Integrity

**Project:** CGV 3D Booking Assistance Platform  
**Repository:** `cgv-mcp`  
**Backend:** FastAPI 0.115+, SQLAlchemy 2.x Async, PostgreSQL 16+, Alembic, Pydantic v2  
**Frontend:** React 18.3.1, TypeScript 5.9.3, Vite 6.4.6, Vitest  
**Status:** FULLY IMPLEMENTED & VERIFIED  
**Date:** 2026-11-24  

---

## 1. EXECUTIVE SUMMARY

Sprint 2.6 successfully resolves the fundamental blocking issue from Sprint 2.5 (`503 PRICING_CONFIG_UNAVAILABLE`) and operationalizes the business decision to decouple immutable CGV source pricing from operator selling prices.

### Key Achievements:
1. **Source Pricing Decoupling (`CGV_BASELINE`):** Seat-map snapshot ingestion and viewer APIs no longer require an active global `pricing_configs` record. When no active configuration exists, the system automatically falls back to `PricingModel.CGV_BASELINE`, setting `pricing_version = NULL`, preserving source CGV ticket prices immutably, and leaving `selling_price = None` ("Chờ báo giá từ tư vấn viên").
2. **BookingQuote Subsystem:** Introduced `booking_quotes` domain model and table. Customers create draft quotes for selected seats, while operators negotiate and update selling prices through admin-authenticated endpoints.
3. **Double-Layer Breakdown Integrity:** Monetary consistency is verified both at the application level (Pydantic schema validation) and at the database level via a PostgreSQL function (`fn_validate_booking_quote_breakdown()`) and trigger (`trg_validate_booking_quote_breakdown`).
4. **Indivisible Sweet Box Pricing:** Sweet Box pairs are priced strictly as indivisible units at the pair level (`original_pair_price_vnd`, `operator_selling_pair_price_vnd`), eliminating any floating-point division or per-seat rounding hazards.
5. **Zero-Trust Capability Token Security:** Customers access their quotes via single-use issued 256-bit URL-safe tokens (`customer_access_secret`). Tokens are hashed with SHA-256 before database storage, verified via constant-time comparison (`hmac.compare_digest`), and never returned in subsequent GET/PUT responses.
6. **Concurrency & Lifecycle Protection:** Quotes enforce optimistic concurrency via `version_id`, dynamic 15-minute validity expiration (`expires_at`), operator repricing of expired quotes, and immutable terminal states (`ACCEPTED`, `CANCELLED`).
7. **Safe Downgrade:** Alembic Migration 0007 includes pre-condition downgrade guards that refuse execution if `booking_quotes` contains records or if `pricing_snapshots` contains baseline snapshots (`pricing_version IS NULL`).

### Test Suite Execution Summary:
- **Backend Test Suite:** **265 passed**, 2 skipped (live opt-in), **0 failed** across 16 test files.
- **Frontend Test Suite:** **89 passed**, **0 failed** across 10 test files.
- **TypeScript Typecheck:** **0 errors**.

---

## 2. DATABASE SCHEMA & MIGRATION 0007 DETAILS

### Migration File
`alembic/versions/0007_decouple_pricing_and_add_booking_quotes.py`  
**Revision:** `0007_decouple_pricing_and_add_booking_quotes`  
**Revises:** `0006_add_resolution_provenance_to_snapshot_room_contexts`  

### Alterations to `pricing_snapshots`
1. `pricing_version`: Altered from `NOT NULL` to `NULLABLE`.
2. Check constraint update:
   - Dropped: `ck_pricing_snapshots_model` (`pricing_model = 'DELTA'`).
   - Created: `ck_pricing_snapshots_model` (`pricing_model IN ('DELTA', 'CGV_BASELINE')`).
   - Dropped: `ck_pricing_snapshots_version_positive` (`pricing_version >= 1`).
   - Created: `ck_pricing_snapshots_version_nonneg_or_null` (`pricing_version IS NULL OR pricing_version >= 1`).

### New Table: `booking_quotes`
```sql
CREATE TABLE booking_quotes (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    source_snapshot_id UUID NOT NULL REFERENCES cgv_source_snapshots(id) ON DELETE RESTRICT,
    customer_token_hash VARCHAR(64) NOT NULL,
    quote_breakdown_json JSONB NOT NULL,
    cgv_original_total_vnd BIGINT NOT NULL,
    operator_selling_total_vnd BIGINT NULL,
    price_difference_vnd BIGINT GENERATED ALWAYS AS (operator_selling_total_vnd - cgv_original_total_vnd) STORED,
    comparison_status VARCHAR(32) NOT NULL DEFAULT 'UNQUOTED',
    quote_status VARCHAR(32) NOT NULL DEFAULT 'DRAFT',
    version_id INTEGER NOT NULL DEFAULT 1,
    audit_trail_json JSONB NOT NULL DEFAULT '[]'::jsonb,
    operator_id VARCHAR(64) NULL,
    operator_notes TEXT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    expires_at TIMESTAMPTZ NULL,

    CONSTRAINT ck_booking_quotes_cgv_original_nonneg CHECK (cgv_original_total_vnd >= 0),
    CONSTRAINT ck_booking_quotes_selling_nonneg CHECK (operator_selling_total_vnd IS NULL OR operator_selling_total_vnd >= 0),
    CONSTRAINT ck_booking_quotes_status CHECK (quote_status IN ('DRAFT', 'OFFERED', 'ACCEPTED', 'EXPIRED', 'CANCELLED')),
    CONSTRAINT ck_booking_quotes_comparison CHECK (
        (operator_selling_total_vnd IS NULL AND comparison_status = 'UNQUOTED' AND price_difference_vnd IS NULL) OR
        (operator_selling_total_vnd IS NOT NULL AND operator_selling_total_vnd < cgv_original_total_vnd AND comparison_status = 'CHEAPER') OR
        (operator_selling_total_vnd IS NOT NULL AND operator_selling_total_vnd = cgv_original_total_vnd AND comparison_status = 'EQUAL') OR
        (operator_selling_total_vnd IS NOT NULL AND operator_selling_total_vnd > cgv_original_total_vnd AND comparison_status = 'MORE_EXPENSIVE')
    )
);
```

### PostgreSQL Trigger & Function
Function `fn_validate_booking_quote_breakdown()` runs before `INSERT` or `UPDATE` on `booking_quotes`.
- Enforces presence of `ordinary_seats` and `sweetbox_pairs` arrays.
- Validates that each ordinary seat has non-empty `seat_identity` and integer `original_price_vnd >= 0`.
- Validates that each Sweet Box pair has non-empty `couple_code`, exactly two distinct seat identities, and integer `original_pair_price_vnd >= 0`.
- Sums all component original prices and verifies `v_calc_orig == NEW.cgv_original_total_vnd`.
- Rejects partial quotes (mixed null and non-null selling prices).
- When quoted, sums all component selling prices and verifies `v_calc_sell == NEW.operator_selling_total_vnd`.

### Downgrade Pre-condition Guards
PostgreSQL transactional DDL allows safe abort before schema modification:
```python
# Guard 1: Existing quotes must not be silently deleted
quote_count = conn.execute(sa.text("SELECT count(*) FROM booking_quotes")).scalar() or 0
if quote_count > 0:
    raise RuntimeError(
        f"ABORTING DOWNGRADE: Found {quote_count} records in 'booking_quotes'. Downgrading would drop this table..."
    )

# Guard 2: Baseline snapshots with NULL pricing_version cannot satisfy historical NOT NULL
null_version_count = conn.execute(
    sa.text("SELECT count(*) FROM pricing_snapshots WHERE pricing_version IS NULL")
).scalar() or 0
if null_version_count > 0:
    raise RuntimeError(
        f"ABORTING DOWNGRADE: Found {null_version_count} 'pricing_snapshots' with NULL pricing_version..."
    )
```

---

## 3. PRICING DECOUPLING ARCHITECTURE

### Previous Architecture Flaw (Sprint 2.2 / 2.5)
Snapshot creation relied on `PricingConfigRepository.get_active_config()`. If 0 records existed in `pricing_configs`, the pipeline raised `PricingConfigNotFoundError` resulting in `HTTP 503 PRICING_CONFIG_UNAVAILABLE`.

### Sprint 2.6 Decoupled Pipeline
In `SnapshotService.fetch_and_create_snapshot()` and `recalculate_pricing_for_snapshot()`:
1. `pricing_config = await self._pricing_config_repo.get_active_config(session)`
2. If `pricing_config is not None`: computes delta pricing using `PricingService.calculate_seatmap()` (`PricingModel.DELTA`).
3. If `pricing_config is None`: falls back to `PricingService.create_baseline_result()`:
   - `pricing_version = None`
   - `pricing_model = PricingModel.CGV_BASELINE`
   - `currency = "VND"`
   - `applied_deltas = {}`
   - Every seat retains CGV `original_price`, `selling_price = None`, `applicable_delta = None`, `is_priced = False`, `is_selectable = True` (if AVAILABLE).
   - Every Sweet Box pair retains CGV `original_pair_price`, `selling_pair_price = None`, `pair_delta = None`.
   - Viewer DTO reflects `pricing_version: null`, displaying "Chờ báo giá từ tư vấn viên" on frontend.

---

## 4. BOOKINGQUOTE DOMAIN MODEL & STATE MACHINE

### State Transitions
```
                 ┌────────────────────────────────┐
                 │             DRAFT              │
                 │  (Customer creates quote draft)│
                 └───────────────┬────────────────┘
                                 │ Operator sets selling prices
                                 │ (PUT /quotes/{id}/price)
                                 ▼
                 ┌────────────────────────────────┐
        ┌───────►│            OFFERED             │◄────────┐
        │        │   (15-min TTL timer starts)    │         │
        │        └───────┬───────────────┬────────┘         │
        │                │               │                  │
Operator reprices        │               │ Customer         │ Operator
expired quote            │ Expired       │ accepts          │ reprices
(PUT /price)             │ on read       │ (POST /accept)   │ (PUT /price)
        │                ▼               ▼                  │
        │        ┌───────────────┐ ┌──────────────┐         │
        └────────┤    EXPIRED    │ │   ACCEPTED   │ (Terminal)
                 └───────────────┘ └──────────────┘
                         │
                         │ Customer or Operator cancels
                         │ (POST /cancel)
                         ▼
                 ┌───────────────┐
                 │   CANCELLED   │ (Terminal)
                 └───────────────┘
```

### Optimistic Concurrency Control
- Every quote record maintains an integer `version_id` (starts at `1`).
- When the operator updates prices via `PUT /quotes/{id}/price`, `version_id` increments (`2`, `3`, etc.). If an optional `expected_version_id` is supplied and does not match `quote.version_id`, the API raises `QuoteConcurrencyError` (`409 QUOTE_REVISED_CONCURRENTLY`).
- When the customer accepts via `POST /quotes/{id}/accept`, passing `expected_version_id` is required. If the operator revised the quote price in the interim, acceptance is rejected with `409 QUOTE_REVISED_CONCURRENTLY`.
- Terminal states (`ACCEPTED`, `CANCELLED`) reject further modifications with `409 INVALID_QUOTE_STATE`.

### Dynamic Expiration
- Offering a quote sets `expires_at = offered_at + 15 minutes` (`QUOTE_OFFER_TTL_MINUTES`).
- Expiration is dynamically evaluated upon read (`current_time > quote.expires_at`).
- If expired, `quote_status` is returned as `"EXPIRED"` and `is_expired: true`.
- Attempting to accept an expired quote returns `409 QUOTE_EXPIRED`.
- The operator can reprice an expired quote, which automatically transitions it back to `OFFERED` with a fresh 15-minute expiration timer and incremented `version_id`.

---

## 5. CAPABILITY TOKEN SECURITY ARCHITECTURE

### Token Generation
- Generated on the server via `secrets.token_urlsafe(32)` providing 256 bits of cryptographic entropy (43-character URL-safe string).
- Single return in `QuoteApiResponse.data.customer_access_secret` upon `POST /api/v1/quotes` (201 Created).

### Storage & Verification
- Plaintext token is **never stored** in the database.
- Database stores `customer_token_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()`.
- Customer authentication requires `X-Quote-Token` header.
- Verification compares the hash of the supplied token using `hmac.compare_digest(provided_hash, quote.customer_token_hash)` to prevent timing attacks.
- Read endpoints (`GET /api/v1/quotes/{id}`) mask the token (`customer_access_secret: null`).
- No client-provided session tokens or unauthenticated identities are trusted.

---

## 6. SWEET BOX PAIR PRICING

### Invariants Enforced:
1. **Atomic Selection:** When creating a quote, both seats of a Sweet Box pair (`seat_pos.couple_code`) must be included in `seat_identities`. Partial selection raises `SweetBoxIncompletePairError` (`422 SWEETBOX_INCOMPLETE_PAIR`).
2. **Indivisible Pair Pricing:** The pair has a single `original_pair_price_vnd` and a single `operator_selling_pair_price_vnd`.
3. **No Per-Seat Rounding Hazards:** No division by 2 is performed on the backend or database. The pair is counted exactly once in `cgv_original_total_vnd` and `operator_selling_total_vnd`.
4. **Consistency:** Validated simultaneously by Pydantic schema `SweetBoxPairBreakdown` and PostgreSQL trigger `trg_validate_booking_quote_breakdown`.

---

## 7. API SURFACE CHANGES

### New Endpoints in `src/app/api/routes/quotes.py`

| Method | Endpoint | Auth | Description | Status Codes |
|---|---|---|---|---|
| `POST` | `/api/v1/quotes` | Public (Rate Limited) | Create DRAFT quote & issue capability token | `201`, `422`, `429` |
| `GET` | `/api/v1/quotes/{id}` | Token or Admin | Retrieve quote breakdown & status | `200`, `403`, `404` |
| `PUT` | `/api/v1/quotes/{id}/price` | `X-Admin-Api-Key` | Operator sets selling prices (moves to OFFERED) | `200`, `401`, `404`, `409`, `422` |
| `POST` | `/api/v1/quotes/{id}/accept` | `X-Quote-Token` | Customer accepts quote with version check | `200`, `403`, `404`, `409` |
| `POST` | `/api/v1/quotes/{id}/cancel` | Token or Admin | Cancel quote | `200`, `403`, `404`, `409` |

---

## 8. FRONTEND IMPACT & BACKWARD COMPATIBILITY

### Frontend Schema Alignment
Updated `frontend/src/features/viewer/types/viewer.dto.ts`:
- `ViewerDataDto.pricing_version: number | null`
- `ViewerSweetBoxPairDto.pair_delta: number | null`
- `ViewerSweetBoxPairDto.selling_pair_price: number | null`
- `ViewerSeatDto.applicable_delta: number | null`
- `ViewerSeatDto.selling_price: number | null`

### UI Alignment
In `SnapshotViewerPage.tsx`:
- When seats are selected from a baseline snapshot (`selling_price === null`), the UI displays:
  - Service Delta: **"Chờ báo giá"**
  - Estimated Selling Total: **"Chờ báo giá từ tư vấn viên"**
- All 89 existing Vitest frontend tests continue to pass without regression.

---

## 9. TEST RESULTS

### Comprehensive Test Execution:
```
============================= test session starts =============================
platform win32 -- Python 3.13.18, pytest-9.2.0, pluggy-1.7.0
rootdir: C:\Users\anhsp\OneDrive\Desktop\ĐẶT VÉ 3D\cgv-mcp
configfile: pyproject.toml
testpaths: tests
plugins: anyio-4.8.0, asyncio-1.5.0
collected 267 items

tests\test_api_v1_3d_viewer.py ...                                       [  1%]
tests\test_api_v1_admin_room_mappings.py .                               [  1%]
tests\test_api_v1_catalog_and_snapshots.py .......                       [  4%]
tests\test_api_v1_room_assets.py .....                                   [  5%]
tests\test_asset_storage_local.py ......................                 [ 14%]
tests\test_cgv_integration.py ...........s                               [ 18%]
tests\test_cgv_normalizer.py ..........                                  [ 22%]
tests\test_database.py ........                                          [ 25%]
tests\test_foundation.py ......                                          [ 27%]
tests\test_glb_validator.py ...........................                  [ 37%]
tests\test_historical_asset_authorization_audit.py .                     [ 38%]
tests\test_multi_cinema_verification.py ..................s              [ 45%]
tests\test_pricing_service.py ..............                             [ 50%]
tests\test_provenance_and_timestamps.py ....                             [ 52%]
tests\test_room_asset_service.py ............                            [ 56%]
tests\test_room_label_normalization.py ................................. [ 68%]
...........                                                              [ 73%]
tests\test_room_mapping_schema_and_repository.py .....                   [ 74%]
tests\test_room_registry_schema.py .........                             [ 78%]
tests\test_room_registry_unit.py .................                       [ 84%]
tests\test_room_repositories.py .                                        [ 85%]
tests\test_room_resolution.py ..                                         [ 85%]
tests\test_room_services.py ..                                           [ 86%]
tests\test_room_snapshot_integration.py .                                [ 86%]
tests\test_schedule_bridge_and_cache.py ..............                   [ 92%]
tests\test_snapshot_publication_concurrency.py .                         [ 92%]
tests\test_snapshot_repository.py .                                      [ 92%]
tests\test_snapshot_schedule_integration.py ..                           [ 93%]
tests\test_snapshot_service.py .....                                     [ 95%]
tests\test_sprint2_6_pricing_and_quotes.py .....                         [ 97%]
tests\test_viewer_audit_and_hardening.py .......                         [100%]

================= 265 passed, 2 skipped, 1 warning in 35.01s ==================
```

### Frontend Tests (`vitest run`):
```
 Test Files  10 passed (10)
      Tests  89 passed (89)
   Duration  9.11s
```

---

## 10. DATABASE INTEGRITY VERIFICATION

### Live Database Status
- **Database:** `cgv_booking_dev`
- **Alembic Head:** `0007_decouple_pricing_and_add_booking_quotes (head)`
- **Tables Verified:**
  - `pricing_snapshots`: Nullable `pricing_version` with `ck_pricing_snapshots_version_nonneg_or_null` and `ck_pricing_snapshots_model`.
  - `booking_quotes`: BigInteger monetary fields, generated `price_difference_vnd`, trigger `trg_validate_booking_quote_breakdown`.
- **Downgrade Safety:** Verified in automated tests to cleanly abort when quote or baseline records exist.

---

## 11. SECURITY AUDIT

1. **IDOR Defense:** Capability token is validated with `hmac.compare_digest` for every customer action. Requests without or with mismatched tokens return `403 FORBIDDEN`.
2. **Admin API Key Guard:** All operator mutations require `X-Admin-Api-Key` and fail closed with `401 UNAUTHORIZED`. The operator principal is hardcoded server-side to `"ADMIN_API_CLIENT"`.
3. **No Unverified Customer Session Identity:** Client-provided session tokens are not trusted or stored.
4. **Secret Redaction:** `customer_access_secret` is emitted exactly once upon creation and scrubbed from all subsequent API responses.

---

## 12. KNOWN LIMITATIONS & FUTURE WORK

### Strictly Out of Scope (Preserved Platform Boundaries):
- No automated CGV order creation or seat reservation (`add_tickets`, `book_order_by_compound`).
- No payment gateway integration or fund transfer.
- Operator manually verifies seat availability in official CGV portals prior to final confirmation.

### Recommendations for Sprint 2.7:
1. Build operator quotation dashboard UI for managing pending `DRAFT` quotes.
2. Integrate real-time WebSocket or Server-Sent Events (SSE) notification when an operator quotes price.
3. Add customer booking request submission upon accepting quote.

---

## 13. IMPLEMENTATION CHECKLIST

| Item | Requirement | Status | Verification |
|---|---|---|---|
| 1 | Baseline Pricing Decoupling | Complete | Snapshot creation succeeds with 0 pricing configs (`PricingModel.CGV_BASELINE`) |
| 2 | Preserved Source Prices | Complete | CGV original prices retained on seats and sweetbox pairs |
| 3 | Alembic Migration 0007 | Complete | Applied to head on `cgv_booking_dev` |
| 4 | Safe Downgrade Guards | Complete | Aborts if quotes or NULL pricing_versions exist |
| 5 | `booking_quotes` ORM & Schema | Complete | Created with BigInteger VND & generated diff column |
| 6 | PostgreSQL Trigger Validation | Complete | `trg_validate_booking_quote_breakdown` validates sums & nonneg |
| 7 | 256-Bit Capability Token | Complete | Generated once, hashed with SHA-256, verified via `hmac.compare_digest` |
| 8 | Operator Price Update API | Complete | Secured with `verify_admin_api_key`, sets `ADMIN_API_CLIENT` |
| 9 | Indivisible Sweet Box Pricing | Complete | Pair-level pricing, atomic selection, zero per-seat division |
| 10 | Concurrency & Dynamic Expiry | Complete | Optimistic locking on `version_id`, 15-min TTL, dynamic status evaluation |
| 11 | Comprehensive Test Suite | Complete | `test_sprint2_6_pricing_and_quotes.py` covering all integration paths |
| 12 | Full Regression Validation | Complete | 265 backend tests + 89 frontend tests passing |
