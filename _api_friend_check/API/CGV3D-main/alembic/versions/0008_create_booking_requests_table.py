"""create booking requests and idempotency tables

Revision ID: 0008_create_booking_requests_table
Revises: 0007_decouple_pricing_and_add_booking_quotes
Create Date: 2026-11-26 14:40:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0008_create_booking_requests_table"
down_revision: Union[str, Sequence[str], None] = "0007_decouple_pricing_and_add_booking_quotes"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Create booking_requests and idempotency_records tables with triggers and constraints."""
    # -------------------------------------------------------------------------
    # 1. CREATE BOOKING REQUESTS TABLE
    # -------------------------------------------------------------------------
    op.create_table(
        "booking_requests",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("booking_quote_id", postgresql.UUID(as_uuid=True), nullable=False, unique=True),
        sa.Column("source_snapshot_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("request_status", sa.String(length=32), nullable=False, server_default="PENDING_REVIEW"),
        sa.Column("customer_name", sa.String(length=128), nullable=False),
        sa.Column("customer_phone", sa.String(length=32), nullable=False),
        sa.Column("customer_email", sa.String(length=255), nullable=True),
        sa.Column("customer_notes", sa.Text(), nullable=True),
        sa.Column("customer_request_secret_hash", sa.String(length=64), nullable=False),
        sa.Column("customer_access_secret_hash", sa.String(length=64), nullable=False),
        sa.Column("assigned_operator_id", sa.String(length=64), nullable=True),
        sa.Column("fulfilling_operator_id", sa.String(length=64), nullable=True),
        sa.Column("operator_internal_notes", sa.Text(), nullable=True),
        sa.Column("operator_public_notes", sa.Text(), nullable=True),
        sa.Column("cancellation_reason", sa.Text(), nullable=True),
        sa.Column("rejection_reason", sa.Text(), nullable=True),
        sa.Column("rejection_code", sa.String(length=64), nullable=True),
        sa.Column("cgv_booking_ref", sa.String(length=64), nullable=True),
        sa.Column("ticket_delivery_method", sa.String(length=32), nullable=True),
        sa.Column("ticket_delivery_recipient", sa.String(length=255), nullable=True),
        sa.Column("agreed_cgv_original_total_vnd", sa.BigInteger(), nullable=False),
        sa.Column("agreed_operator_selling_total_vnd", sa.BigInteger(), nullable=False),
        sa.Column("agreed_breakdown_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column(
            "audit_trail_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column("version_id", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("claim_deadline_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("verification_deadline_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("payment_deadline_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("fulfillment_deadline_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("claimed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("verification_started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("availability_confirmed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("payment_confirmed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("cgv_purchase_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("ticket_delivery_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["booking_quote_id"],
            ["booking_quotes.id"],
            name="fk_booking_requests_booking_quote_id",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["source_snapshot_id"],
            ["cgv_source_snapshots.id"],
            name="fk_booking_requests_source_snapshot_id",
            ondelete="RESTRICT",
        ),
        sa.CheckConstraint(
            "request_status IN ("
            "'PENDING_REVIEW', "
            "'UNDER_VERIFICATION', "
            "'AVAILABILITY_CONFIRMED', "
            "'AWAITING_CUSTOMER_PAYMENT', "
            "'FULFILLED', "
            "'REJECTED_UNAVAILABLE', "
            "'REJECTED_PRICE_CHANGED', "
            "'CANCELLED_CUSTOMER', "
            "'CANCELLED_OPERATOR'"
            ")",
            name="ck_booking_requests_status_valid",
        ),
        sa.CheckConstraint(
            "agreed_cgv_original_total_vnd >= 0",
            name="ck_booking_requests_agreed_cgv_nonneg",
        ),
        sa.CheckConstraint(
            "agreed_operator_selling_total_vnd >= 0",
            name="ck_booking_requests_agreed_selling_nonneg",
        ),
        sa.CheckConstraint(
            "ticket_delivery_method IS NULL OR ticket_delivery_method IN ("
            "'ZALO', 'SMS', 'EMAIL', 'DIRECT_DOWNLOAD', 'PHONE_CALL'"
            ")",
            name="ck_booking_requests_ticket_delivery_method_valid",
        ),
        sa.CheckConstraint(
            "request_status != 'FULFILLED' OR ("
            "cgv_booking_ref IS NOT NULL AND "
            "cgv_purchase_at IS NOT NULL AND "
            "fulfilling_operator_id IS NOT NULL AND "
            "ticket_delivery_at IS NOT NULL AND "
            "ticket_delivery_method IS NOT NULL"
            ")",
            name="ck_booking_requests_fulfilled_has_evidence",
        ),
        sa.CheckConstraint(
            "claimed_at IS NULL OR assigned_operator_id IS NOT NULL",
            name="ck_booking_requests_claimed_has_operator",
        ),
        sa.CheckConstraint(
            "payment_confirmed_at IS NULL OR availability_confirmed_at IS NOT NULL",
            name="ck_booking_requests_payment_confirmed",
        ),
        sa.CheckConstraint(
            "closed_at IS NULL OR request_status IN ("
            "'FULFILLED', "
            "'REJECTED_UNAVAILABLE', "
            "'REJECTED_PRICE_CHANGED', "
            "'CANCELLED_CUSTOMER', "
            "'CANCELLED_OPERATOR'"
            ")",
            name="ck_booking_requests_closed_terminal",
        ),
    )

    op.create_index("ix_booking_requests_booking_quote_id", "booking_requests", ["booking_quote_id"], unique=True)
    op.create_index("ix_booking_requests_source_snapshot_id", "booking_requests", ["source_snapshot_id"])
    op.create_index(
        "ix_booking_requests_customer_request_secret_hash",
        "booking_requests",
        ["customer_request_secret_hash"],
    )
    op.create_index(
        "ix_booking_requests_customer_access_secret_hash",
        "booking_requests",
        ["customer_access_secret_hash"],
    )
    op.create_index(
        "ix_booking_requests_status_created",
        "booking_requests",
        ["request_status", "created_at"],
    )
    op.create_index(
        "ix_booking_requests_assigned_operator",
        "booking_requests",
        ["assigned_operator_id", "request_status"],
    )
    op.create_index(
        "ix_booking_requests_claim_deadline",
        "booking_requests",
        ["claim_deadline_at", "request_status"],
    )
    op.create_index(
        "ix_booking_requests_payment_deadline",
        "booking_requests",
        ["payment_deadline_at", "request_status"],
    )
    op.create_index(
        "ix_booking_requests_fulfillment_deadline",
        "booking_requests",
        ["fulfillment_deadline_at", "request_status"],
    )

    # -------------------------------------------------------------------------
    # 2. CREATE IDEMPOTENCY RECORDS TABLE
    # -------------------------------------------------------------------------
    op.create_table(
        "idempotency_records",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("request_fingerprint", sa.String(length=64), nullable=False, unique=True),
        sa.Column("idempotency_key", sa.String(length=128), nullable=False),
        sa.Column("endpoint", sa.String(length=255), nullable=False),
        sa.Column("booking_quote_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("booking_request_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("response_status_code", sa.Integer(), nullable=False),
        sa.Column("encrypted_response_payload", sa.LargeBinary(), nullable=False),
        sa.Column("encryption_nonce", sa.LargeBinary(), nullable=False),
        sa.Column("auth_tag", sa.LargeBinary(), nullable=False),
        sa.Column("key_derivation_salt", sa.LargeBinary(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["booking_quote_id"],
            ["booking_quotes.id"],
            name="fk_idempotency_records_booking_quote_id",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["booking_request_id"],
            ["booking_requests.id"],
            name="fk_idempotency_records_booking_request_id",
            ondelete="SET NULL",
        ),
    )

    op.create_index(
        "ix_idempotency_records_fingerprint",
        "idempotency_records",
        ["request_fingerprint"],
        unique=True,
    )
    op.create_index(
        "ix_idempotency_records_quote_key",
        "idempotency_records",
        ["booking_quote_id", "idempotency_key"],
    )
    op.create_index(
        "ix_idempotency_records_expires_at",
        "idempotency_records",
        ["expires_at"],
    )
    op.create_index(
        "ix_idempotency_records_booking_request_id",
        "idempotency_records",
        ["booking_request_id"],
    )

    # -------------------------------------------------------------------------
    # 3. CREATE BOOKING REQUEST AGREED BREAKDOWN VALIDATION TRIGGER
    # -------------------------------------------------------------------------
    op.execute("""
    CREATE OR REPLACE FUNCTION fn_validate_booking_request_agreed_breakdown()
    RETURNS TRIGGER AS $$
    DECLARE
        v_ord_count INT := 0;
        v_sb_count INT := 0;
        v_calc_orig BIGINT := 0;
        v_calc_sell BIGINT := 0;
        v_elem JSONB;
        v_orig_val JSONB;
        v_sell_val JSONB;
        v_orig_int BIGINT;
        v_sell_int BIGINT;
        v_total_components INT := 0;
    BEGIN
        -- 1. Check breakdown is an object
        IF NEW.agreed_breakdown_json IS NULL OR jsonb_typeof(NEW.agreed_breakdown_json) <> 'object' THEN
            RAISE EXCEPTION 'agreed_breakdown_json must be a JSON object';
        END IF;

        -- 2. Check ordinary_seats and sweetbox_pairs are present and are arrays
        IF NOT (NEW.agreed_breakdown_json ? 'ordinary_seats') OR jsonb_typeof(NEW.agreed_breakdown_json->'ordinary_seats') <> 'array' THEN
            RAISE EXCEPTION 'agreed_breakdown_json must contain an array "ordinary_seats"';
        END IF;

        IF NOT (NEW.agreed_breakdown_json ? 'sweetbox_pairs') OR jsonb_typeof(NEW.agreed_breakdown_json->'sweetbox_pairs') <> 'array' THEN
            RAISE EXCEPTION 'agreed_breakdown_json must contain an array "sweetbox_pairs"';
        END IF;

        v_ord_count := jsonb_array_length(NEW.agreed_breakdown_json->'ordinary_seats');
        v_sb_count := jsonb_array_length(NEW.agreed_breakdown_json->'sweetbox_pairs');
        v_total_components := v_ord_count + v_sb_count;

        -- 3. A breakdown with no components is invalid
        IF v_total_components = 0 THEN
            RAISE EXCEPTION 'agreed_breakdown_json must contain at least one seat or sweetbox pair';
        END IF;

        -- 4. Process ordinary_seats
        FOR v_elem IN SELECT * FROM jsonb_array_elements(NEW.agreed_breakdown_json->'ordinary_seats') LOOP
            IF jsonb_typeof(v_elem) <> 'object' THEN
                RAISE EXCEPTION 'Each ordinary_seat in agreed_breakdown_json must be a JSON object';
            END IF;

            IF NOT (v_elem ? 'seat_identity') OR jsonb_typeof(v_elem->'seat_identity') <> 'string' OR length(trim(v_elem->>'seat_identity')) = 0 THEN
                RAISE EXCEPTION 'Each ordinary_seat in agreed_breakdown_json must have a non-empty string seat_identity';
            END IF;

            -- Validate original_price_vnd
            v_orig_val := v_elem->'original_price_vnd';
            IF v_orig_val IS NULL OR jsonb_typeof(v_orig_val) <> 'number' THEN
                RAISE EXCEPTION 'ordinary_seat % is missing a valid numeric original_price_vnd', v_elem->>'seat_identity';
            END IF;
            BEGIN
                v_orig_int := (v_orig_val #>> '{}')::BIGINT;
            EXCEPTION WHEN OTHERS THEN
                RAISE EXCEPTION 'ordinary_seat % has non-integer original_price_vnd %', v_elem->>'seat_identity', v_orig_val;
            END;
            IF v_orig_int < 0 THEN
                RAISE EXCEPTION 'ordinary_seat % has negative original_price_vnd %', v_elem->>'seat_identity', v_orig_int;
            END IF;
            v_calc_orig := v_calc_orig + v_orig_int;

            -- Validate operator_selling_price_vnd (MANDATORY in agreed breakdown)
            v_sell_val := v_elem->'operator_selling_price_vnd';
            IF v_sell_val IS NULL OR jsonb_typeof(v_sell_val) <> 'number' THEN
                RAISE EXCEPTION 'ordinary_seat % in agreed_breakdown_json must have a valid numeric operator_selling_price_vnd', v_elem->>'seat_identity';
            END IF;
            BEGIN
                v_sell_int := (v_sell_val #>> '{}')::BIGINT;
            EXCEPTION WHEN OTHERS THEN
                RAISE EXCEPTION 'ordinary_seat % has non-integer operator_selling_price_vnd %', v_elem->>'seat_identity', v_sell_val;
            END;
            IF v_sell_int < 0 THEN
                RAISE EXCEPTION 'ordinary_seat % has negative operator_selling_price_vnd %', v_elem->>'seat_identity', v_sell_int;
            END IF;
            v_calc_sell := v_calc_sell + v_sell_int;
        END LOOP;

        -- 5. Process sweetbox_pairs
        FOR v_elem IN SELECT * FROM jsonb_array_elements(NEW.agreed_breakdown_json->'sweetbox_pairs') LOOP
            IF jsonb_typeof(v_elem) <> 'object' THEN
                RAISE EXCEPTION 'Each sweetbox_pair in agreed_breakdown_json must be a JSON object';
            END IF;

            IF NOT (v_elem ? 'couple_code') OR jsonb_typeof(v_elem->'couple_code') <> 'string' OR length(trim(v_elem->>'couple_code')) = 0 THEN
                RAISE EXCEPTION 'Each sweetbox_pair in agreed_breakdown_json must have a non-empty string couple_code';
            END IF;

            IF NOT (v_elem ? 'seat_identities') OR jsonb_typeof(v_elem->'seat_identities') <> 'array' OR jsonb_array_length(v_elem->'seat_identities') <> 2 THEN
                RAISE EXCEPTION 'sweetbox_pair % must contain an array seat_identities of exactly 2 items', v_elem->>'couple_code';
            END IF;

            -- Validate original_pair_price_vnd
            v_orig_val := v_elem->'original_pair_price_vnd';
            IF v_orig_val IS NULL OR jsonb_typeof(v_orig_val) <> 'number' THEN
                RAISE EXCEPTION 'sweetbox_pair % is missing a valid numeric original_pair_price_vnd', v_elem->>'couple_code';
            END IF;
            BEGIN
                v_orig_int := (v_orig_val #>> '{}')::BIGINT;
            EXCEPTION WHEN OTHERS THEN
                RAISE EXCEPTION 'sweetbox_pair % has non-integer original_pair_price_vnd %', v_elem->>'couple_code', v_orig_val;
            END;
            IF v_orig_int < 0 THEN
                RAISE EXCEPTION 'sweetbox_pair % has negative original_pair_price_vnd %', v_elem->>'couple_code', v_orig_int;
            END IF;
            v_calc_orig := v_calc_orig + v_orig_int;

            -- Validate operator_selling_pair_price_vnd (MANDATORY in agreed breakdown)
            v_sell_val := v_elem->'operator_selling_pair_price_vnd';
            IF v_sell_val IS NULL OR jsonb_typeof(v_sell_val) <> 'number' THEN
                RAISE EXCEPTION 'sweetbox_pair % in agreed_breakdown_json must have a valid numeric operator_selling_pair_price_vnd', v_elem->>'couple_code';
            END IF;
            BEGIN
                v_sell_int := (v_sell_val #>> '{}')::BIGINT;
            EXCEPTION WHEN OTHERS THEN
                RAISE EXCEPTION 'sweetbox_pair % has non-integer operator_selling_pair_price_vnd %', v_elem->>'couple_code', v_sell_val;
            END;
            IF v_sell_int < 0 THEN
                RAISE EXCEPTION 'sweetbox_pair % has negative operator_selling_pair_price_vnd %', v_elem->>'couple_code', v_sell_int;
            END IF;
            v_calc_sell := v_calc_sell + v_sell_int;
        END LOOP;

        -- 6. Check selling total arithmetic
        IF v_calc_sell <> NEW.agreed_operator_selling_total_vnd THEN
            RAISE EXCEPTION 'Agreed breakdown selling sum (%) does not match agreed_operator_selling_total_vnd (%)', v_calc_sell, NEW.agreed_operator_selling_total_vnd;
        END IF;

        -- 7. Check original total arithmetic
        IF v_calc_orig <> NEW.agreed_cgv_original_total_vnd THEN
            RAISE EXCEPTION 'Agreed breakdown original sum (%) does not match agreed_cgv_original_total_vnd (%)', v_calc_orig, NEW.agreed_cgv_original_total_vnd;
        END IF;

        RETURN NEW;
    END;
    $$ LANGUAGE plpgsql;
    """)

    op.execute("""
    CREATE TRIGGER trg_validate_booking_request_agreed_breakdown
    BEFORE INSERT OR UPDATE ON booking_requests
    FOR EACH ROW
    EXECUTE FUNCTION fn_validate_booking_request_agreed_breakdown();
    """)

    # -------------------------------------------------------------------------
    # 4. CREATE TERMINAL STATE GUARD TRIGGER
    # -------------------------------------------------------------------------
    op.execute("""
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
            RAISE EXCEPTION 'Cannot update booking request % in terminal state %', OLD.id, OLD.request_status;
        END IF;
        RETURN NEW;
    END;
    $$ LANGUAGE plpgsql;
    """)

    op.execute("""
    CREATE TRIGGER trg_validate_booking_request_terminal_guard
    BEFORE UPDATE ON booking_requests
    FOR EACH ROW
    EXECUTE FUNCTION fn_validate_booking_request_terminal_guard();
    """)


def downgrade() -> None:
    """Safely downgrade migration 0008, checking destructive preconditions before any DDL."""
    # -------------------------------------------------------------------------
    # 0. DESTRUCTIVE PRE-CONDITION GUARDS (BEFORE ANY DDL EXECUTION)
    # -------------------------------------------------------------------------
    conn = op.get_bind()

    # Guard 1: Existing booking requests must not be silently deleted
    request_count = conn.execute(sa.text("SELECT count(*) FROM booking_requests")).scalar() or 0
    if request_count > 0:
        raise RuntimeError(
            f"REFUSING DESTRUCTIVE DOWNGRADE: booking_requests table contains {request_count} records. "
            "Downgrading would permanently destroy live customer booking requests. "
            "Manual review and explicit data backup required."
        )

    # -------------------------------------------------------------------------
    # 1. DROP TRIGGERS AND FUNCTIONS
    # -------------------------------------------------------------------------
    op.execute("DROP TRIGGER IF EXISTS trg_validate_booking_request_terminal_guard ON booking_requests;")
    op.execute("DROP FUNCTION IF EXISTS fn_validate_booking_request_terminal_guard();")

    op.execute("DROP TRIGGER IF EXISTS trg_validate_booking_request_agreed_breakdown ON booking_requests;")
    op.execute("DROP FUNCTION IF EXISTS fn_validate_booking_request_agreed_breakdown();")

    # -------------------------------------------------------------------------
    # 2. DROP TABLES
    # -------------------------------------------------------------------------
    op.drop_table("idempotency_records")
    op.drop_table("booking_requests")
