# SPRINT 2.6 — FINAL PRICING ARCHITECTURE AMENDMENT
## Comprehensive Audit, Schema Verification, Quote Security, & Sweet Box Canonical Calculation

**Project:** CGV 3D Booking Assistance Platform  
**Document ID:** ARCH-AMENDMENT-2026-11-24-03  
**Status:** DESIGN AUDIT & DOCUMENTATION COMPLETE — APPROVED FOR IMPLEMENTATION  
**Date:** 2026-11-24  
**Author:** Principal System Architect & Lead 3D Backend Engineer  

---

## EXECUTIVE SUMMARY

This document serves as the binding architectural amendment to `PRICING_ARCHITECTURE_FINAL_APPROVAL.md`. It resolves every open technical, security, monetary, and migration question with mathematical rigor based on a thorough inspection of the actual physical codebase, Alembic migrations 0001–0006, and existing FastAPI authentication dependencies.

### Summary of Key Architectural Decisions
1. **Physical Schema Reality:** The database currently contains zero user, customer session, or quote tables. The head migration is `0006_add_resolution_provenance_to_snapshot_room_contexts`. Migration 0007 will introduce `booking_quotes` and decouple `pricing_snapshots` with zero breaking changes.
2. **64-bit Integer VND:** All newly introduced monetary fields in `booking_quotes` are typed as PostgreSQL `BIGINT` / SQLAlchemy `BigInteger`. Floating-point arithmetic is strictly prohibited.
3. **Dynamic, Configurable Expiration:** The 15-minute validity window is treated as an environment-configurable setting (`QUOTE_OFFER_TTL_MINUTES`, default 15) pending formal business approval. Quotes in `DRAFT` do not expire on a hardcoded 15m timer; `expires_at` is set explicitly when transitioned to `OFFERED`.
4. **Verified Operator Authentication:** The platform currently relies on a shared `ADMIN_API_KEY`. Requests to modify prices are guarded by `verify_admin_api_key`. The application does **not** trust unverified `operator_id` fields in request bodies; it records the authenticated administrative principal.
5. **Airtight Sweet Box Invariant:** Sweet Box pairs are quoted and counted strictly at the pair level. There is zero division or rounding into individual seat prices. Complete atomic validation prevents partial, duplicate, or invalid pair quotes.
6. **Database-Enforced Status Consistency:** `comparison_status` is guaranteed never to contradict `operator_selling_total_vnd` and `cgv_original_total_vnd` via a PostgreSQL `CHECK` constraint.
7. **Capability Token Security:** Customer access is governed by 256-bit entropy capability secrets (`quote_secret`). The database stores only `sha256(quote_secret)`. UUID enumeration and IDOR attacks are mathematically eliminated.
8. **Safe Downgrade Guard:** Migration 0007 includes an active guard against destructive downgrades if baseline snapshots with `NULL` pricing versions exist in the database.

---

## 1. INSPECTION OF ACTUAL EXISTING DATABASE SCHEMA

### A. Current Alembic Migrations Audit (0001–0006)
A direct audit of `cgv-mcp/alembic/versions/` reveals the following migration sequence:
- `0001_create_pricing_configs`: Creates `pricing_configs` table with `CHECK (pricing_model = 'DELTA')`, `CHECK (pricing_version >= 1)`, and single-active partial index.
- `0002_create_snapshot_tables`: Creates `cgv_source_snapshots` and `pricing_snapshots` tables.
- `0003_create_room_registry_tables`: Creates 3D model and room registry tables (`cinema_rooms`, `room_models`, `room_seat_anchors`, `room_seat_mappings`, `room_model_publications`, `snapshot_room_contexts`).
- `0004_create_cgv_room_mappings_table`: Introduces `cgv_room_mappings` and widens `alembic_version.version_num` to `VARCHAR(64)`.
- `0005_allow_conflict_snapshot_room_status`: Updates check constraint on `snapshot_room_contexts.resolution_status` to allow `'CONFLICT'`.
- `0006_add_resolution_provenance_to_snapshot_room_contexts`: Adds non-null `metadata_json` column to `snapshot_room_contexts`.

### B. Current Table Schemas & Exact Constraint Names
#### 1. `cgv_source_snapshots`
- Primary Key: `id` (`UUID`)
- Columns: `cinema_id VARCHAR(64)`, `session_id VARCHAR(64)`, `show_date VARCHAR(32)`, `retrieved_at TIMESTAMPTZ`, `source_payload_json JSONB`, `diagnostics_json JSONB`, `created_at TIMESTAMPTZ`.
- Indexes: `ix_cgv_source_snapshots_showtime_retrieved`, `ix_cgv_source_snapshots_retrieved_at`.

#### 2. `pricing_snapshots`
- Primary Key: `id` (`UUID`)
- Columns:
  - `source_snapshot_id UUID NOT NULL` &rarr; FK `fk_pricing_snapshots_source_snapshot_id` to `cgv_source_snapshots(id)` (`ON DELETE RESTRICT`)
  - `pricing_version INTEGER NOT NULL` &rarr; FK `fk_pricing_snapshots_pricing_version` to `pricing_configs(pricing_version)` (`ON DELETE RESTRICT`)
  - `pricing_model VARCHAR(32) NOT NULL`
  - `currency VARCHAR(8) NOT NULL`
  - `source_type VARCHAR(32) NOT NULL`
  - `applied_deltas_json JSONB NOT NULL`
  - `pricing_result_json JSONB NOT NULL`
  - `diagnostics_json JSONB NOT NULL`
  - `pricing_calculated_at TIMESTAMPTZ NOT NULL`
  - `created_at TIMESTAMPTZ NOT NULL`
- Existing Constraints:
  - `ck_pricing_snapshots_version_positive`: `CHECK (pricing_version >= 1)`
  - `ck_pricing_snapshots_model_delta`: `CHECK (pricing_model = 'DELTA')`
  - `ck_pricing_snapshots_currency_vnd`: `CHECK (currency = 'VND')`
  - `ck_pricing_snapshots_source_type`: `CHECK (source_type IN ('CGV_FETCH', 'PRICING_REFRESH'))`
- Existing Indexes:
  - `ix_pricing_snapshots_source_latest`: `(source_snapshot_id, pricing_calculated_at, created_at)`
  - `ix_pricing_snapshots_source_version`: `(source_snapshot_id, pricing_version)`
  - `ix_pricing_snapshots_pricing_version`: `(pricing_version)`

### C. The Root Blocker in `SnapshotService`
In `src/app/services/snapshots/service.py`:
- Line 202: Calls `self._pricing_config_repo.get_active_config(session)`. If `None`, raises `PricingConfigNotFoundError("No active global pricing configuration exists.")` &rarr; mapped to HTTP `503 PRICING_CONFIG_UNAVAILABLE`.
- Line 232: Attempts to insert into `pricing_snapshots` where `pricing_version` cannot be `NULL` and `pricing_model` must be `'DELTA'`.

---

## 2. MONETARY DATA TYPES & 64-BIT INTEGER ARITHMETIC

### A. Data Type Specification
All monetary values introduced for quoting and commercial negotiation must use:
- **PostgreSQL:** `BIGINT` (signed 64-bit integer, range: $-9.22 \times 10^{18}$ to $+9.22 \times 10^{18}$).
- **SQLAlchemy:** `sa.BigInteger` / `Mapped[int]`.
- **TypeScript:** `number` (validated as `Number.isSafeInteger(n)` up to $9 \times 10^{15}$, far exceeding any VND transaction).

### B. Audit of Existing Pricing Fields
- Existing `pricing_configs` columns (`standard_delta_vnd`, `vip_delta_vnd`, `sweet_box_delta_vnd`) use `INTEGER` (signed 32-bit integer, max $\approx 2.14 \times 10^9$ VND $\approx 2.14$ billion VND).
- `source_payload_json` and `pricing_result_json` store monetary numbers in `JSONB`, where numbers are stored as arbitrary-precision decimals without 32-bit truncation.
- **Safety Evaluation:** A 32-bit signed integer can hold up to 2,147,483,647 VND. While this is sufficient for single-ticket deltas, order totals and group bookings can theoretically scale.
- **Migration Decision:** We do **not** modify existing historical columns in `pricing_configs` or `pricing_snapshots` to avoid modifying historical migrations. All **new** columns in `booking_quotes` will strictly use `BIGINT`.

### C. Floating-Point Prohibition
Under no circumstances may `float` be used for VND arithmetic:
- No division operations without integer remainder handling.
- No percentage multiplication without explicit integer truncation / rounding specification.
- Every currency calculation must satisfy:
  $$\forall p \in \text{Prices}, \quad p \in \mathbb{Z}, \quad p \ge 0$$

---

## 3. QUOTE EXPIRATION POLICY & DYNAMIC ENFORCEMENT

### A. Business Rule Clarification
1. The 15-minute validity period is an operational recommendation, **not** a confirmed business rule.
2. Therefore:
   - Expiration TTL is made configurable via `Settings.QUOTE_OFFER_TTL_MINUTES: int = 15`.
   - `expires_at` is **not** set to a premature 15-minute window while the quote is in `DRAFT`.
   - `expires_at` is set explicitly when an operator transitions the quote to `OFFERED`.
   - Quotes in `DRAFT` have `expires_at = NULL` (or a long idle TTL, e.g., 24 hours, to allow customer browsing without timeout).

### B. Dynamic Lifecycle & Expiry Enforcement
All timestamps are strictly timezone-aware UTC (`DateTime(timezone=True)`):
1. **On Read (`GET /api/v1/quotes/{id}`):**
   ```python
   current_time = datetime.now(timezone.utc)
   effective_status = quote.quote_status
   if quote.quote_status == "OFFERED" and quote.expires_at is not None:
       if current_time > quote.expires_at:
           effective_status = "EXPIRED"
   ```
   The client receives `quote_status = "EXPIRED"` dynamically, even if a background cron job has not yet updated the database.
2. **On Accept (`POST /api/v1/quotes/{id}/accept`):**
   - Must verify `quote.quote_status == 'OFFERED'`.
   - Must verify `datetime.now(timezone.utc) <= quote.expires_at`.
   - If expired, rejects immediately with HTTP `409 CONFLICT` (Code: `QUOTE_EXPIRED`, Message: `Báo giá đã hết hạn. Vui lòng liên hệ tư vấn viên để nhận báo giá mới.`).
3. **On Reprice (`PUT /api/v1/quotes/{id}/price`):**
   - Sets `expires_at = datetime.now(timezone.utc) + timedelta(minutes=settings.QUOTE_OFFER_TTL_MINUTES)`.
   - Transitions quote status to `OFFERED`.

---

## 4. OPERATOR IDENTITY & AUTHORIZATION ARCHITECTURE

### A. Inspection of Current Authentication Mechanism
Audit of `src/app/core/config.py` and `src/app/api/dependencies.py` reveals:
- The system only implements `ADMIN_API_KEY`.
- Authentication is enforced via `verify_admin_api_key`, checking header `X-Admin-Api-Key` using constant-time comparison `hmac.compare_digest`.
- There are **no** operator user accounts, passwords, JWT tokens, or database records in the current codebase.

### B. MVP Authorization Boundary
1. **Never Trust Request Body `operator_id`:**
   A client request body specifying `"operator_id": "admin_user_01"` is unverified user input. It must **never** be treated as verified identity.
2. **MVP Principal Derivation:**
   - Any request to `PUT /api/v1/quotes/{id}/price` requires valid administrative authentication via `verify_admin_api_key`.
   - In MVP, the authenticated principal is recorded as `"ADMIN_CLIENT"` (or extracted from an optional verified header `X-Operator-Identity` passed by an internal administrative gateway, sanitized against `^[a-zA-Z0-9_.-]{1,64}$`).
   - If no identity header is provided, the database records `operator_id = "ADMIN_API_CLIENT"`.
3. **Future RBAC Separation (Sprint 3.x):**
   When formal operator authentication (JWT/OAuth2) is introduced in Sprint 3.x, the endpoint dependency will extract `operator_id` directly from verified token claims (`sub`).

---

## 5. CANONICAL QUOTE PRICING STRUCTURE & SWEET BOX ACCOUNTING

### A. Component Pricing Model
To ensure that `operator_selling_total_vnd` can never contradict its constituent items, quotes use an itemized canonical structure:

```mermaid
flowchart TD
    Quote["BookingQuoteRecord"]
    Quote --> Breakdown["quote_breakdown_json (Canonical Structure)"]
    
    Breakdown --> Ord["ordinary_seats[]<br/>• seat_identity<br/>• original_price_vnd<br/>• operator_selling_price_vnd"]
    Breakdown --> SB["sweetbox_pairs[]<br/>• couple_code<br/>• seat_identities: [s1, s2]<br/>• original_pair_price_vnd<br/>• operator_selling_pair_price_vnd"]

    Ord --> SumOrd["Sum of Ordinary Selling Prices"]
    SB --> SumSB["Sum of Sweet Box Selling Pair Prices"]
    
    SumOrd & SumSB --> TotalSelling["Authoritative operator_selling_total_vnd<br/>(Must equal SumOrd + SumSB)"]
```

### B. Sweet Box Strict Pair Invariants
1. **Atomic Validation:**
   - Every Sweet Box entry must contain `seat_identities` with `len == 2`.
   - Both seats must exist in the source snapshot and share the same `couple_code`.
   - Neither seat may appear in `ordinary_seats` or in any other Sweet Box pair.
2. **Single Occurrence Pair Accounting:**
   - The CGV original pair price $P_{\text{orig\_pair}}$ is extracted once from `source_price` (e.g., 302,000 VND).
   - The operator specifies a single selling pair price $P_{\text{sell\_pair}}$ (e.g., 270,000 VND).
   - The pair price is **never** divided into 135,000 VND per seat and re-summed.
3. **Authoritative Summation Formula:**
   $$\text{cgv\_original\_total\_vnd} = \sum_{i \in \text{Ordinary}} P_{\text{orig\_seat}, i} + \sum_{j \in \text{SweetBox}} P_{\text{orig\_pair}, j}$$
   $$\text{operator\_selling\_total\_vnd} = \sum_{i \in \text{Ordinary}} P_{\text{sell\_seat}, i} + \sum_{j \in \text{SweetBox}} P_{\text{sell\_pair}, j}$$

### C. Storage Structure Decision
- **Chosen Architecture:** Canonical JSON breakdown (`quote_breakdown_json`) combined with top-level `BIGINT` columns (`cgv_original_total_vnd`, `operator_selling_total_vnd`, `price_difference_vnd`).
- **Why this is optimal:**
  - Avoids creating an unnecessary `booking_quote_items` child table for transactions that average 2–4 seats.
  - Allows atomic ACID writes in a single row lock (`SELECT FOR UPDATE`).
  - Strict Python Pydantic validation guarantees that `operator_selling_total_vnd == sum(components)` before any database write occurs.

---

## 6. DATABASE-ENFORCED COMPARISON STATUS CONSISTENCY

To guarantee that `comparison_status` and `price_difference_vnd` can **never** disagree with the monetary totals, consistency is enforced directly at the database engine level.

### A. Generated Column for Price Difference
```sql
price_difference_vnd BIGINT GENERATED ALWAYS AS (operator_selling_total_vnd - cgv_original_total_vnd) STORED
```

### B. Exhaustive Consistency Check Constraint
The database enforces:
```sql
CONSTRAINT ck_booking_quotes_status_consistency CHECK (
    -- Case 1: Unquoted (Selling price is NULL)
    (
        operator_selling_total_vnd IS NULL 
        AND comparison_status = 'UNQUOTED' 
        AND price_difference_vnd IS NULL
    )
    OR
    -- Case 2: Cheaper than CGV (Selling price < CGV Original, Delta < 0)
    (
        operator_selling_total_vnd IS NOT NULL 
        AND operator_selling_total_vnd < cgv_original_total_vnd 
        AND comparison_status = 'CHEAPER' 
        AND price_difference_vnd < 0
    )
    OR
    -- Case 3: Exactly Equal to CGV (Selling price == CGV Original, Delta == 0)
    (
        operator_selling_total_vnd IS NOT NULL 
        AND operator_selling_total_vnd = cgv_original_total_vnd 
        AND comparison_status = 'EQUAL' 
        AND price_difference_vnd = 0
    )
    OR
    -- Case 4: More Expensive than CGV (Selling price > CGV Original, Delta > 0)
    (
        operator_selling_total_vnd IS NOT NULL 
        AND operator_selling_total_vnd > cgv_original_total_vnd 
        AND comparison_status = 'MORE_EXPENSIVE' 
        AND price_difference_vnd > 0
    )
)
```
> [!NOTE]
> This constraint is evaluated on every INSERT and UPDATE. No application bug or partial update can ever commit a record where `operator_selling_total_vnd < cgv_original_total_vnd` but `comparison_status` is not `'CHEAPER'`.

---

## 7. CUSTOMER SESSION & QUOTE CAPABILITY SECURITY

### A. Clarification on Customer Session
- The platform currently has **no authenticated customer login system** (no user tables, no JWT tokens).
- Therefore, a client-provided `customer_session_token` (e.g. from localStorage) is merely an unverified client correlation string. It is **not** proof of identity or ownership.
- The system must not claim that `customer_session_token` prevents unauthorized access.

### B. Capability Token Pattern (True Security Perimeter)
To prevent IDOR, quote hijacking, and UUID enumeration:
1. **Minting:**
   - On `POST /api/v1/quotes`, the server generates:
     ```python
     raw_token = secrets.token_urlsafe(32)  # 256 bits of cryptographically secure entropy
     token_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
     ```
2. **Storage:**
   - `booking_quotes.customer_token_hash` stores the 64-character SHA-256 hex string.
   - The database **never** stores `raw_token`.
3. **Delivery:**
   - `raw_token` is returned **exactly once** in the `POST /api/v1/quotes` response as `customer_access_secret`.
4. **Verification:**
   - For all customer operations (`GET /quotes/{id}`, `POST /quotes/{id}/accept`, `POST /quotes/{id}/cancel`), the client must supply header:
     `X-Quote-Token: <raw_token>`
   - The server computes `hashlib.sha256(header_token.encode("utf-8")).hexdigest()` and verifies it using:
     ```python
     if not hmac.compare_digest(computed_hash, quote.customer_token_hash):
         raise HTTPException(status_code=403, detail={"code": "QUOTE_FORBIDDEN", "message": "Invalid access token."})
     ```
5. **Log Redaction:**
   - `X-Quote-Token` is registered in FastAPI middleware redactor filters.
   - Server access logs record `quote_id` but redact all token values.

---

## 8. API LIFECYCLE & CONCURRENCY SPECIFICATION

```mermaid
stateDiagram-v2
    [*] --> DRAFT : POST /quotes (Customer)
    
    DRAFT --> OFFERED : PUT /quotes/{id}/price (Operator Auth)\n[Sets expires_at = now + TTL]
    DRAFT --> CANCELLED : POST /quotes/{id}/cancel (Customer or Operator)

    OFFERED --> OFFERED : PUT /quotes/{id}/price (Reprice)\n[Updates version_id & resets expires_at]
    OFFERED --> ACCEPTED : POST /quotes/{id}/accept (Customer Token)\n[Validates now <= expires_at]
    OFFERED --> CANCELLED : POST /quotes/{id}/cancel
    OFFERED --> EXPIRED : Dynamically evaluated when now > expires_at

    ACCEPTED --> [*]
    CANCELLED --> [*]
    EXPIRED --> OFFERED : Reprice by Operator
    EXPIRED --> [*]
```

### A. Repricing & Audit Trail Policy
When an operator reprices an existing `OFFERED` or `EXPIRED` quote:
- We do **not** orphan the quote or create a new quote UUID.
- The record's `version_id` is incremented (`version_id = version_id + 1`).
- The update appends an immutable entry to `audit_trail_json`:
  ```json
  [
    {
      "timestamp": "2026-11-24T15:10:00Z",
      "action": "PRICE_OFFERED",
      "old_selling_total_vnd": null,
      "new_selling_total_vnd": 200000,
      "operator_id": "ADMIN_CLIENT",
      "operator_notes": "First offer"
    }
  ]
  ```
- `expires_at` is reset to `now + TTL`.
- **Optimistic Concurrency Control:** When a customer calls `POST /quotes/{id}/accept`, the request includes `expected_version_id`. If an operator modified the price concurrently, the version check fails with HTTP `409 CONFLICT` (Code: `QUOTE_REVISED_CONCURRENTLY`), forcing the customer to view the latest price before confirming.

---

## 9. MIGRATION 0007 SPECIFICATION & SAFE DOWNGRADE GUARD

### A. Exact Database Changes
1. **`pricing_snapshots` Adjustments:**
   - Drop check constraint `ck_pricing_snapshots_model_delta`.
   - Add check constraint `ck_pricing_snapshots_model_valid`:
     `pricing_model IN ('DELTA', 'CGV_BASELINE', 'ORIGINAL_PASS_THROUGH', 'UNQUOTED')`
   - Drop check constraint `ck_pricing_snapshots_version_positive`.
   - Add check constraint `ck_pricing_snapshots_version_nonneg_or_null`:
     `pricing_version IS NULL OR pricing_version >= 1`
   - Alter column `pricing_version`: change `nullable=False` &rarr; `nullable=True`.
2. **`booking_quotes` Creation:**
   - Columns:
     - `id UUID PRIMARY KEY DEFAULT gen_random_uuid()`
     - `source_snapshot_id UUID NOT NULL REFERENCES cgv_source_snapshots(id) ON DELETE RESTRICT`
     - `customer_session_token VARCHAR(128) NOT NULL`
     - `customer_token_hash VARCHAR(64) NOT NULL`
     - `quote_breakdown_json JSONB NOT NULL`
     - `cgv_original_total_vnd BIGINT NOT NULL`
     - `operator_selling_total_vnd BIGINT NULL`
     - `price_difference_vnd BIGINT GENERATED ALWAYS AS (operator_selling_total_vnd - cgv_original_total_vnd) STORED`
     - `comparison_status VARCHAR(32) NOT NULL DEFAULT 'UNQUOTED'`
     - `quote_status VARCHAR(32) NOT NULL DEFAULT 'DRAFT'`
     - `version_id INTEGER NOT NULL DEFAULT 1`
     - `audit_trail_json JSONB NOT NULL DEFAULT '[]'::jsonb`
     - `operator_id VARCHAR(64) NULL`
     - `operator_notes TEXT NULL`
     - `created_at TIMESTAMPTZ NOT NULL DEFAULT now()`
     - `updated_at TIMESTAMPTZ NOT NULL DEFAULT now()`
     - `expires_at TIMESTAMPTZ NULL`
   - Constraints:
     - `ck_booking_quotes_cgv_original_nonneg`: `cgv_original_total_vnd >= 0`
     - `ck_booking_quotes_selling_nonneg`: `operator_selling_total_vnd IS NULL OR operator_selling_total_vnd >= 0`
     - `ck_booking_quotes_status_consistency`: (The exhaustive 4-way consistency check from Section 6)
     - `ck_booking_quotes_status`: `quote_status IN ('DRAFT', 'OFFERED', 'ACCEPTED', 'EXPIRED', 'CANCELLED')`

### B. Safe Downgrade Guard
If `downgrade()` is invoked after baseline snapshots with `pricing_version IS NULL` have been created:
- A naive `ALTER COLUMN pricing_version SET NOT NULL` would crash PostgreSQL.
- Downgrade script must perform an active safety check:
  ```python
  conn = op.get_bind()
  null_count = conn.execute(
      sa.text("SELECT count(*) FROM pricing_snapshots WHERE pricing_version IS NULL")
  ).scalar()
  if null_count > 0:
      raise RuntimeError(
          f"ABORTING DOWNGRADE: Found {null_count} pricing_snapshots with NULL pricing_version. "
          "Restoring NOT NULL constraint would fail or require data deletion. "
          "Archive or re-link baseline snapshots before downgrading."
      )
  ```
This guarantees zero accidental data destruction.

---

## 10. COMPREHENSIVE TEST MATRIX

| Test Identifier | Category | Test Objective & Verification |
| :--- | :--- | :--- |
| `test_migration_0007_upgrade_downgrade` | DB / Alembic | Applies migration 0007 on clean DB, tests rollback guard when NULL rows exist. |
| `test_snapshot_creation_without_pricing_config` | Integration | Creates snapshot when `pricing_configs` has 0 rows. Asserts 200/201, `pricing_model = 'CGV_BASELINE'`. |
| `test_viewer_descriptor_baseline_rendering` | Integration | Asserts `original_price` is populated, `selling_price is None`, `is_selectable is True` for `AVAILABLE` seats. |
| `test_quote_creation_capability_token` | Security | Verifies `customer_access_secret` is returned once, stored as SHA-256 hash in DB. |
| `test_quote_idor_protection` | Security | Verifies `GET /quotes/{id}` without valid `X-Quote-Token` returns HTTP 403 Forbidden. |
| `test_operator_price_update_auth` | Security | Verifies `PUT /quotes/{id}/price` requires `X-Admin-Api-Key`. Unauthenticated calls fail with 401. |
| `test_sweetbox_pair_pricing_arithmetic` | Calculation | Tests pair price 302,000 VND vs quote 270,000 VND &rarr; $\Delta = -32,000$, `CHEAPER`. No per-seat rounding. |
| `test_status_consistency_db_constraint` | Integrity | Attempts direct SQL insert with conflicting status (e.g., selling > cgv but status = CHEAPER). Asserts DB check constraint violation. |
| `test_quote_expiry_rejection` | Business Logic | Sets `expires_at` in the past. Asserts `POST /accept` returns 409 Conflict (`QUOTE_EXPIRED`). |
| `test_concurrent_reprice_optimistic_lock` | Concurrency | Client accepts with stale `version_id`. Asserts 409 Conflict (`QUOTE_REVISED_CONCURRENTLY`). |

---

## 11. REMAINING BUSINESS DECISIONS FOR THE OWNER

The following 2 operational parameters can be adjusted at any time via configuration:
1. **Default Quote Offer TTL:**
   - Current Default: `QUOTE_OFFER_TTL_MINUTES = 15`.
   - Can be adjusted via `.env` without database migrations.
2. **Draft Retention Period:**
   - Should unquoted `DRAFT` requests be auto-cleaned after 24 hours, or retained indefinitely for audit? (Default: retained for audit).

---

## ARCHITECTURAL VERDICT

```text
================================================================================
FINAL VERDICT: READY FOR IMPLEMENTATION
================================================================================
All audits are complete.
All constraint names, types (BIGINT), security hashes, and invariants are verified.
Zero production code or database tables were modified during this task.
Implementation of Sprint 2.6 is fully specified and ready to execute.
================================================================================
```
