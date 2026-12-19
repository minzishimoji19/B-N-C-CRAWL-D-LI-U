# SPRINT 2.6 — FINAL IMPLEMENTATION GATE
## Architecture Corrections, Schema Enforcement, Concurrency Invariants, & Downgrade Safety

**Project:** CGV 3D Booking Assistance Platform  
**Document ID:** ARCH-GATE-2026-11-24-04  
**Status:** FINAL IMPLEMENTATION GATE CLEARED — READY TO CODE  
**Date:** 2026-11-24  
**Author:** Principal System Architect & Lead 3D Backend Engineer  

---

## EXECUTIVE SUMMARY

This document establishes the final, immutable implementation gate for Sprint 2.6. It resolves all remaining design details:
1. **Downgrade Safety:** Migration 0007 downgrade checks all destructive pre-conditions before executing any DDL. If quotes or unversioned snapshots exist, downgrade aborts cleanly without altering state.
2. **Elimination of Unverified Identity:** Client-provided `customer_session_token` and unverified headers (`X-Operator-Identity`) are removed from the domain model and schema. Customer access relies strictly on 256-bit entropy capability tokens (`customer_token_hash`).
3. **Truthful Operator Identity:** In MVP, operator operations authenticate the administrative client via `verify_admin_api_key`. The system derives `operator_id = 'ADMIN_API_CLIENT'`. No false claim of individual operator attribution is made.
4. **Database-Enforced Quote Breakdown Integrity:** A PostgreSQL validation trigger (`trg_validate_quote_breakdown`) mathematically enforces that `operator_selling_total_vnd` and `cgv_original_total_vnd` match the exact sum of constituent ordinary seats and Sweet Box pairs in `quote_breakdown_json`.
5. **Airtight Concurrency & Expiration Lifecycle:** Quote updates use PostgreSQL `SELECT FOR UPDATE` and `version_id` optimistic concurrency. Repricing an `OFFERED` or dynamically `EXPIRED` quote increments `version_id` and resets `expires_at`. Accepting a concurrently repriced quote fails with HTTP `409 CONFLICT`.

---

## 1. EXACT CORRECTIONS TO MIGRATION 0007

### A. Summary of Corrections from Previous Drafts
- **Removed:** `customer_session_token` column (eliminating unverified client session tracking).
- **Enforced:** `BigInteger` for all monetary columns.
- **Added:** PostgreSQL trigger function `fn_validate_booking_quote_breakdown` to guarantee canonical JSON breakdown matches top-level totals.
- **Added:** Exhaustive pre-DDL safety check in `downgrade()` protecting against accidental data loss.

### B. Complete Migration Script: `0007_decouple_pricing_and_add_booking_quotes.py`

```python
"""decouple pricing snapshots and add booking quotes

Revision ID: 0007_decouple_pricing_and_add_booking_quotes
Revises: 0006_add_resolution_provenance_to_snapshot_room_contexts
Create Date: 2026-11-24 22:30:00.000000
"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0007_decouple_pricing_and_add_booking_quotes"
down_revision: Union[str, Sequence[str], None] = "0006_add_resolution_provenance_to_snapshot_room_contexts"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # -------------------------------------------------------------------------
    # 1. DECOUPLE PRICING SNAPSHOTS FROM PRICING CONFIGS
    # -------------------------------------------------------------------------
    op.drop_constraint("ck_pricing_snapshots_model_delta", "pricing_snapshots", type_="check")
    op.create_check_constraint(
        "ck_pricing_snapshots_model_valid",
        "pricing_snapshots",
        "pricing_model IN ('DELTA', 'CGV_BASELINE', 'ORIGINAL_PASS_THROUGH', 'UNQUOTED')"
    )

    op.alter_column("pricing_snapshots", "pricing_version", existing_type=sa.Integer(), nullable=True)

    op.drop_constraint("ck_pricing_snapshots_version_positive", "pricing_snapshots", type_="check")
    op.create_check_constraint(
        "ck_pricing_snapshots_version_nonneg_or_null",
        "pricing_snapshots",
        "pricing_version IS NULL OR pricing_version >= 1"
    )

    # -------------------------------------------------------------------------
    # 2. CREATE BOOKING QUOTES TABLE
    # -------------------------------------------------------------------------
    op.create_table(
        "booking_quotes",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("source_snapshot_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("customer_token_hash", sa.String(length=64), nullable=False),
        sa.Column("quote_breakdown_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("cgv_original_total_vnd", sa.BigInteger(), nullable=False),
        sa.Column("operator_selling_total_vnd", sa.BigInteger(), nullable=True),
        sa.Column(
            "price_difference_vnd",
            sa.BigInteger(),
            sa.Computed("operator_selling_total_vnd - cgv_original_total_vnd", persisted=True),
            nullable=True
        ),
        sa.Column("comparison_status", sa.String(length=32), nullable=False, server_default="UNQUOTED"),
        sa.Column("quote_status", sa.String(length=32), nullable=False, server_default="DRAFT"),
        sa.Column("version_id", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("audit_trail_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("operator_id", sa.String(length=64), nullable=True),
        sa.Column("operator_notes", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["source_snapshot_id"],
            ["cgv_source_snapshots.id"],
            name="fk_booking_quotes_source_snapshot_id",
            ondelete="RESTRICT"
        ),
        sa.CheckConstraint("cgv_original_total_vnd >= 0", name="ck_booking_quotes_cgv_original_nonneg"),
        sa.CheckConstraint("operator_selling_total_vnd IS NULL OR operator_selling_total_vnd >= 0", name="ck_booking_quotes_selling_nonneg"),
        sa.CheckConstraint("quote_status IN ('DRAFT', 'OFFERED', 'ACCEPTED', 'EXPIRED', 'CANCELLED')", name="ck_booking_quotes_status"),
        sa.CheckConstraint(
            """(
                (operator_selling_total_vnd IS NULL AND comparison_status = 'UNQUOTED' AND price_difference_vnd IS NULL)
                OR
                (operator_selling_total_vnd IS NOT NULL AND operator_selling_total_vnd < cgv_original_total_vnd AND comparison_status = 'CHEAPER' AND price_difference_vnd < 0)
                OR
                (operator_selling_total_vnd IS NOT NULL AND operator_selling_total_vnd = cgv_original_total_vnd AND comparison_status = 'EQUAL' AND price_difference_vnd = 0)
                OR
                (operator_selling_total_vnd IS NOT NULL AND operator_selling_total_vnd > cgv_original_total_vnd AND comparison_status = 'MORE_EXPENSIVE' AND price_difference_vnd > 0)
            )""",
            name="ck_booking_quotes_status_consistency"
        )
    )

    op.create_index("ix_booking_quotes_snapshot_id", "booking_quotes", ["source_snapshot_id"])
    op.create_index("ix_booking_quotes_token_hash", "booking_quotes", ["customer_token_hash"])
    op.create_index("ix_booking_quotes_status_expires", "booking_quotes", ["quote_status", "expires_at"])

    # -------------------------------------------------------------------------
    # 3. CREATE BREAKDOWN INTEGRITY VALIDATION TRIGGER
    # -------------------------------------------------------------------------
    op.execute("""
    CREATE OR REPLACE FUNCTION fn_validate_booking_quote_breakdown()
    RETURNS TRIGGER AS $$
    DECLARE
        v_calc_orig BIGINT := 0;
        v_calc_sell BIGINT := 0;
        v_has_sell BOOLEAN := false;
        v_item RECORD;
    BEGIN
        -- 1. Sum ordinary seats
        IF NEW.quote_breakdown_json ? 'ordinary_seats' AND jsonb_typeof(NEW.quote_breakdown_json->'ordinary_seats') = 'array' THEN
            FOR v_item IN SELECT * FROM jsonb_to_recordset(NEW.quote_breakdown_json->'ordinary_seats') AS x(original_price_vnd BIGINT, operator_selling_price_vnd BIGINT) LOOP
                v_calc_orig := v_calc_orig + COALESCE(v_item.original_price_vnd, 0);
                IF v_item.operator_selling_price_vnd IS NOT NULL THEN
                    v_calc_sell := v_calc_sell + v_item.operator_selling_price_vnd;
                    v_has_sell := true;
                END IF;
            END LOOP;
        END IF;

        -- 2. Sum sweetbox pairs (counted exactly once per pair)
        IF NEW.quote_breakdown_json ? 'sweetbox_pairs' AND jsonb_typeof(NEW.quote_breakdown_json->'sweetbox_pairs') = 'array' THEN
            FOR v_item IN SELECT * FROM jsonb_to_recordset(NEW.quote_breakdown_json->'sweetbox_pairs') AS x(original_pair_price_vnd BIGINT, operator_selling_pair_price_vnd BIGINT) LOOP
                v_calc_orig := v_calc_orig + COALESCE(v_item.original_pair_price_vnd, 0);
                IF v_item.operator_selling_pair_price_vnd IS NOT NULL THEN
                    v_calc_sell := v_calc_sell + v_item.operator_selling_pair_price_vnd;
                    v_has_sell := true;
                END IF;
            END LOOP;
        END IF;

        -- 3. Assert original total matches
        IF v_calc_orig <> NEW.cgv_original_total_vnd THEN
            RAISE EXCEPTION 'Breakdown original sum (%) does not match cgv_original_total_vnd (%)', v_calc_orig, NEW.cgv_original_total_vnd;
        END IF;

        -- 4. Assert selling total matches if quoted
        IF NEW.operator_selling_total_vnd IS NOT NULL THEN
            IF v_calc_sell <> NEW.operator_selling_total_vnd THEN
                RAISE EXCEPTION 'Breakdown selling sum (%) does not match operator_selling_total_vnd (%)', v_calc_sell, NEW.operator_selling_total_vnd;
            END IF;
        END IF;

        RETURN NEW;
    END;
    $$ LANGUAGE plpgsql;

    CREATE TRIGGER trg_validate_booking_quote_breakdown
    BEFORE INSERT OR UPDATE ON booking_quotes
    FOR EACH ROW
    EXECUTE FUNCTION fn_validate_booking_quote_breakdown();
    """)


def downgrade() -> None:
    # -------------------------------------------------------------------------
    # 0. DESTRUCTIVE PRE-CONDITION GUARDS (BEFORE ANY DDL EXECUTION)
    # -------------------------------------------------------------------------
    conn = op.get_bind()

    # Guard 1: Existing quotes must not be silently deleted
    quote_count = conn.execute(sa.text("SELECT count(*) FROM booking_quotes")).scalar() or 0
    if quote_count > 0:
        raise RuntimeError(
            f"ABORTING DOWNGRADE: Found {quote_count} records in 'booking_quotes'. "
            "Downgrading would drop this table and permanently destroy quote data. "
            "Archive or delete these records manually before downgrading."
        )

    # Guard 2: Baseline snapshots with NULL pricing_version cannot satisfy historical NOT NULL
    null_version_count = conn.execute(
        sa.text("SELECT count(*) FROM pricing_snapshots WHERE pricing_version IS NULL")
    ).scalar() or 0
    if null_version_count > 0:
        raise RuntimeError(
            f"ABORTING DOWNGRADE: Found {null_version_count} 'pricing_snapshots' with NULL pricing_version. "
            "Restoring NOT NULL and positive version constraints would violate table integrity. "
            "Remediate or archive baseline snapshots before downgrading."
        )

    # -------------------------------------------------------------------------
    # 1. DROP TRIGGER & TRIGGER FUNCTION
    # -------------------------------------------------------------------------
    op.execute("DROP TRIGGER IF EXISTS trg_validate_booking_quote_breakdown ON booking_quotes;")
    op.execute("DROP FUNCTION IF EXISTS fn_validate_booking_quote_breakdown();")

    # -------------------------------------------------------------------------
    # 2. DROP BOOKING QUOTES TABLE
    # -------------------------------------------------------------------------
    op.drop_index("ix_booking_quotes_status_expires", table_name="booking_quotes")
    op.drop_index("ix_booking_quotes_token_hash", table_name="booking_quotes")
    op.drop_index("ix_booking_quotes_snapshot_id", table_name="booking_quotes")
    op.drop_table("booking_quotes")

    # -------------------------------------------------------------------------
    # 3. RESTORE HISTORICAL PRICING SNAPSHOT CONSTRAINTS
    # -------------------------------------------------------------------------
    op.drop_constraint("ck_pricing_snapshots_version_nonneg_or_null", "pricing_snapshots", type_="check")
    op.create_check_constraint("ck_pricing_snapshots_version_positive", "pricing_snapshots", "pricing_version >= 1")

    op.alter_column("pricing_snapshots", "pricing_version", existing_type=sa.Integer(), nullable=False)

    op.drop_constraint("ck_pricing_snapshots_model_valid", "pricing_snapshots", type_="check")
    op.create_check_constraint("ck_pricing_snapshots_model_delta", "pricing_snapshots", "pricing_model = 'DELTA'")
```

---

## 2. DOWNGRADE SAFETY & POSTGRESQL TRANSACTIONAL DDL BEHAVIOR

### A. PostgreSQL Transactional DDL
PostgreSQL natively wraps DDL statements (`CREATE TABLE`, `ALTER TABLE`, `DROP TABLE`, `CREATE TRIGGER`) inside transactions. If an unhandled exception or `RuntimeError` is raised at any point during `downgrade()`, PostgreSQL rolls back the transaction.

### B. Why Pre-DDL Checks are Required
Even with transactional DDL, placing safety checks **before any DDL execution** guarantees:
1. **Zero Side-Effects:** No lock escalation, index dropping, or table dropping occurs.
2. **Deterministic Abort:** If either `booking_quotes` has records or `pricing_snapshots` has rows where `pricing_version IS NULL`, the downgrade aborts instantly with zero schema modifications.
3. **No Silent Data Destruction:** Dropping `booking_quotes` when data exists is prohibited.

---

## 3. REMOVAL OF UNVERIFIED CUSTOMER SESSION IDENTITY

### A. Problem Statement
The application has no customer authentication or user accounts. Storing `customer_session_token` implies that ownership is bound to that string, but any client can spoof or generate arbitrary strings.

### B. Resolution
1. **Schema Correction:** `customer_session_token` is **removed entirely** from the `booking_quotes` table.
2. **Cryptographic Capability Pattern:**
   - On `POST /api/v1/quotes`, the backend generates:
     $$\text{raw\_token} = \text{secrets.token\_urlsafe(32)} \quad (\text{256 bits entropy})$$
     $$\text{customer\_token\_hash} = \text{sha256}(\text{raw\_token})$$
   - `booking_quotes.customer_token_hash` stores the 64-character hex hash.
   - The response body returns `raw_token` as `customer_access_secret` **once**.
   - Subsequent calls (`GET /quotes/{id}`, `POST /quotes/{id}/accept`, `POST /quotes/{id}/cancel`) require header `X-Quote-Token: <raw_token>`.
   - The backend computes `sha256(header)` and validates via constant-time `hmac.compare_digest`.
   - Mismatch or absence yields HTTP `403 FORBIDDEN`.
   - `X-Quote-Token` is redacted from all server logs.

---

## 4. REMOVAL OF UNVERIFIED OPERATOR IDENTITY HEADERS

### A. Problem Statement
Accepting `X-Operator-Identity` or reading `operator_id` from request bodies allows callers to forge attribution without credentials.

### B. Resolution
1. **MVP Authentication:**
   - Any operator write (`PUT /api/v1/quotes/{id}/price`) requires `verify_admin_api_key`.
   - The system checks `X-Admin-Api-Key` using `hmac.compare_digest`.
2. **Authoritative Principal Derivation:**
   - The server assigns `operator_id = "ADMIN_API_CLIENT"`.
   - Request bodies attempting to supply `operator_id` are strictly ignored or rejected.
   - We do **not** claim individual operator attribution in MVP.
3. **Future Extension:**
   - Multi-operator attribution is scheduled for Sprint 3.x when a JWT-based operator user directory is built.

---

## 5. FINAL AUTHORIZATION MATRIX

| Endpoint | Role | Authentication Check | Required Secret / Header | Allowed Status Transitions |
| :--- | :--- | :--- | :--- | :--- |
| `POST /api/v1/quotes` | Customer | Public (Rate-limited) | None | Creates `DRAFT` |
| `GET /api/v1/quotes/{id}` | Customer | Capability Token | `X-Quote-Token` (Matches SHA-256) | Read-only |
| `GET /api/v1/quotes/{id}` | Operator | Admin Authorization | `X-Admin-Api-Key` (Bypasses token check) | Read-only |
| `PUT /api/v1/quotes/{id}/price` | Operator | Admin Authorization | `X-Admin-Api-Key` | `DRAFT` $\to$ `OFFERED`<br/>`OFFERED` $\to$ `OFFERED` (Reprice)<br/>`EXPIRED` $\to$ `OFFERED` (Reprice) |
| `POST /api/v1/quotes/{id}/accept` | Customer | Capability Token | `X-Quote-Token` | `OFFERED` $\to$ `ACCEPTED` (Rejects if expired) |
| `POST /api/v1/quotes/{id}/cancel` | Customer / Operator | Capability Token OR Admin | `X-Quote-Token` OR `X-Admin-Api-Key` | `DRAFT`/`OFFERED` $\to$ `CANCELLED` |

---

## 6. CANONICAL QUOTE BREAKDOWN INTEGRITY MECHANISM

### A. The Invariant
`quote_breakdown_json` cannot disagree with `operator_selling_total_vnd` or `cgv_original_total_vnd`.

### B. Dual Enforcement Strategy
1. **Layer 1: Application-Level Pydantic Validation (`QuoteBreakdownSchema`)**
   - Validates that every Sweet Box item has exactly 2 seat identities and a valid `couple_code`.
   - Sums all `original_price_vnd` + `original_pair_price_vnd` and checks equality with `cgv_original_total_vnd`.
   - If quoted, sums all `operator_selling_price_vnd` + `operator_selling_pair_price_vnd` and checks equality with `operator_selling_total_vnd`.
2. **Layer 2: Database Trigger Enforcement (`trg_validate_booking_quote_breakdown`)**
   - Runs `BEFORE INSERT OR UPDATE ON booking_quotes`.
   - Executes PL/pgSQL parsing of `quote_breakdown_json`.
   - Raises a database exception if component sums do not equal top-level columns.
   - Guarantees data integrity even if external scripts or admin tools interact with the database directly.

---

## 7. AUDIT TRAIL, QUOTE LIFECYCLE, & CONCURRENCY SPECIFICATION

### A. Lifecycle State Machine
```mermaid
stateDiagram-v2
    [*] --> DRAFT : POST /quotes (Customer)

    DRAFT --> OFFERED : PUT /quotes/{id}/price (Operator)\n[Sets expires_at = now + TTL]
    DRAFT --> CANCELLED : POST /quotes/{id}/cancel

    OFFERED --> OFFERED : PUT /quotes/{id}/price (Reprice)\n[version_id++, resets expires_at]
    OFFERED --> ACCEPTED : POST /quotes/{id}/accept (Customer)\n[Validates version_id & now <= expires_at]
    OFFERED --> CANCELLED : POST /quotes/{id}/cancel
    OFFERED --> EXPIRED : Dynamically evaluated when now > expires_at

    EXPIRED --> OFFERED : Reprice by Operator\n[version_id++, resets expires_at]
    EXPIRED --> CANCELLED : POST /quotes/{id}/cancel

    ACCEPTED --> [*] : Locked (Zero further price modifications)
    CANCELLED --> [*]
```

### B. Detailed Invariants
1. **Immutable Audit Trail:**
   - `audit_trail_json` is an append-only JSON array maintained by `QuoteService`.
   - Each transition or price adjustment appends:
     ```json
     {
       "version_id": 2,
       "timestamp": "2026-11-24T15:20:00Z",
       "action": "REPRICED",
       "old_selling_total_vnd": 220000,
       "new_selling_total_vnd": 200000,
       "principal": "ADMIN_API_CLIENT",
       "notes": "Applied seasonal discount"
     }
     ```
2. **Locking & Concurrency Serialization:**
   - Any price update or status change uses `SELECT ... FOR UPDATE` within an atomic transaction.
   - `POST /api/v1/quotes/{id}/accept` sends `expected_version_id: int`.
   - If an operator repriced the quote while the customer was reviewing, `version_id` in the database is greater than `expected_version_id`.
   - The transaction aborts with HTTP `409 CONFLICT` (Code: `QUOTE_REVISED_CONCURRENTLY`, Message: `Báo giá vừa được cập nhật. Vui lòng xem lại giá mới trước khi chấp nhận.`).
3. **No Price Modification After `ACCEPTED`:**
   - Once a quote reaches `ACCEPTED`, it is permanently locked.
   - Any subsequent call to `PUT /quotes/{id}/price` fails immediately with HTTP `409 CONFLICT` (Code: `QUOTE_ALREADY_ACCEPTED`).
4. **Dynamic Expiration vs Persisted Status:**
   - On read (`GET`), if stored status is `OFFERED` and `now > expires_at`, the response dynamically projects `quote_status = "EXPIRED"`.
   - If an operator reprices an expired quote, it is revived into `OFFERED` with a fresh TTL window.

---

## 8. SWEET BOX CALCULATION EXAMPLES

### Example 1: Standard Ordinary Seats + Sweet Box Pair
- **Selected Seats:**
  - Ordinary Seat `A01`: CGV original = 110,000 VND. Operator quoted = 100,000 VND.
  - Ordinary Seat `A02`: CGV original = 110,000 VND. Operator quoted = 100,000 VND.
  - Sweet Box Pair `["SB_01", "SB_02"]` (`couple_code = "CP_01"`):
    - Raw CGV pair price (`source_price`) = 302,000 VND.
    - Operator quoted pair price = 270,000 VND.
- **Totals:**
  $$\text{cgv\_original\_total\_vnd} = 110,000 + 110,000 + 302,000 = 522,000 \text{ VND}$$
  $$\text{operator\_selling\_total\_vnd} = 100,000 + 100,000 + 270,000 = 470,000 \text{ VND}$$
  $$\text{price\_difference\_vnd} = 470,000 - 522,000 = -52,000 \text{ VND}$$
  $$\text{comparison\_status} = \text{"CHEAPER"}$$
- **Verification:**
  - Sweet Box pair counted **exactly once** (302,000 VND original, 270,000 VND selling).
  - No rounding or per-seat fractional division.
  - DB Trigger validates $522,000 == 522,000$ and $470,000 == 470,000$.

### Example 2: Rejection of Incomplete Sweet Box Pair
- Customer attempts `seat_identities: ["SB_01"]` without `SB_02`.
- Backend validates pair integrity against source snapshot.
- Transaction is rejected with HTTP `422 UNPROCESSABLE_ENTITY` (Code: `SWEETBOX_INCOMPLETE_PAIR`).

---

## 9. CONCLUSION & FINAL GATE VERDICT

```text
================================================================================
GATE VERDICT: CLEARED FOR SPRINT 2.6 IMPLEMENTATION
================================================================================
- Downgrade safety guards prevent accidental data destruction.
- Unverified session tokens and operator identity headers have been purged.
- Capability token security (256-bit entropy) protects customer quotes.
- Database trigger ensures canonical JSON breakdown matches top-level totals.
- Sweet Box pair pricing invariants are mathematically sealed.
- Concurrency and dynamic expiry rules are deterministic and race-condition free.
================================================================================
```
