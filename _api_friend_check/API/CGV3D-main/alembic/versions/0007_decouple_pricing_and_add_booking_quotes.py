"""decouple pricing snapshots and add booking quotes

Revision ID: 0007_decouple_pricing_and_add_booking_quotes
Revises: 0006_add_resolution_provenance_to_snapshot_room_contexts
Create Date: 2026-11-24 22:30:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0007_decouple_pricing_and_add_booking_quotes"
down_revision: Union[str, Sequence[str], None] = "0006_add_resolution_provenance_to_snapshot_room_contexts"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Decouple pricing snapshots from pricing_configs and create booking_quotes with breakdown trigger."""
    # -------------------------------------------------------------------------
    # 1. DECOUPLE PRICING SNAPSHOTS FROM PRICING CONFIGS
    # -------------------------------------------------------------------------
    op.drop_constraint("ck_pricing_snapshots_model_delta", "pricing_snapshots", type_="check")
    op.create_check_constraint(
        "ck_pricing_snapshots_model_valid",
        "pricing_snapshots",
        "pricing_model IN ('DELTA', 'CGV_BASELINE')",
    )

    op.alter_column(
        "pricing_snapshots",
        "pricing_version",
        existing_type=sa.Integer(),
        nullable=True,
    )

    op.drop_constraint("ck_pricing_snapshots_version_positive", "pricing_snapshots", type_="check")
    op.create_check_constraint(
        "ck_pricing_snapshots_version_nonneg_or_null",
        "pricing_snapshots",
        "pricing_version IS NULL OR pricing_version >= 1",
    )

    # -------------------------------------------------------------------------
    # 2. CREATE BOOKING QUOTES TABLE
    # -------------------------------------------------------------------------
    op.create_table(
        "booking_quotes",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("source_snapshot_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("customer_token_hash", sa.String(length=64), nullable=False),
        sa.Column("quote_breakdown_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("cgv_original_total_vnd", sa.BigInteger(), nullable=False),
        sa.Column("operator_selling_total_vnd", sa.BigInteger(), nullable=True),
        sa.Column(
            "price_difference_vnd",
            sa.BigInteger(),
            sa.Computed("operator_selling_total_vnd - cgv_original_total_vnd", persisted=True),
            nullable=True,
        ),
        sa.Column("comparison_status", sa.String(length=32), nullable=False, server_default="UNQUOTED"),
        sa.Column("quote_status", sa.String(length=32), nullable=False, server_default="DRAFT"),
        sa.Column("version_id", sa.Integer(), nullable=False, server_default="1"),
        sa.Column(
            "audit_trail_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column("operator_id", sa.String(length=64), nullable=True),
        sa.Column("operator_notes", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["source_snapshot_id"],
            ["cgv_source_snapshots.id"],
            name="fk_booking_quotes_source_snapshot_id",
            ondelete="RESTRICT",
        ),
        sa.CheckConstraint("cgv_original_total_vnd >= 0", name="ck_booking_quotes_cgv_original_nonneg"),
        sa.CheckConstraint(
            "operator_selling_total_vnd IS NULL OR operator_selling_total_vnd >= 0",
            name="ck_booking_quotes_selling_nonneg",
        ),
        sa.CheckConstraint(
            "quote_status IN ('DRAFT', 'OFFERED', 'ACCEPTED', 'EXPIRED', 'CANCELLED')",
            name="ck_booking_quotes_status",
        ),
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
            name="ck_booking_quotes_status_consistency",
        ),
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
        v_ord_count INT := 0;
        v_sb_count INT := 0;
        v_calc_orig BIGINT := 0;
        v_calc_sell BIGINT := 0;
        v_elem JSONB;
        v_orig_val JSONB;
        v_sell_val JSONB;
        v_orig_int BIGINT;
        v_sell_int BIGINT;
        v_quoted_count INT := 0;
        v_unquoted_count INT := 0;
        v_total_components INT := 0;
    BEGIN
        -- 1. Check breakdown is an object
        IF NEW.quote_breakdown_json IS NULL OR jsonb_typeof(NEW.quote_breakdown_json) <> 'object' THEN
            RAISE EXCEPTION 'quote_breakdown_json must be a JSON object';
        END IF;

        -- 2. Check ordinary_seats and sweetbox_pairs are present and are arrays
        IF NOT (NEW.quote_breakdown_json ? 'ordinary_seats') OR jsonb_typeof(NEW.quote_breakdown_json->'ordinary_seats') <> 'array' THEN
            RAISE EXCEPTION 'quote_breakdown_json must contain an array "ordinary_seats"';
        END IF;

        IF NOT (NEW.quote_breakdown_json ? 'sweetbox_pairs') OR jsonb_typeof(NEW.quote_breakdown_json->'sweetbox_pairs') <> 'array' THEN
            RAISE EXCEPTION 'quote_breakdown_json must contain an array "sweetbox_pairs"';
        END IF;

        v_ord_count := jsonb_array_length(NEW.quote_breakdown_json->'ordinary_seats');
        v_sb_count := jsonb_array_length(NEW.quote_breakdown_json->'sweetbox_pairs');
        v_total_components := v_ord_count + v_sb_count;

        -- 3. A breakdown with no components is invalid
        IF v_total_components = 0 THEN
            RAISE EXCEPTION 'quote_breakdown_json must contain at least one seat or sweetbox pair';
        END IF;

        -- 4. Process ordinary_seats
        FOR v_elem IN SELECT * FROM jsonb_array_elements(NEW.quote_breakdown_json->'ordinary_seats') LOOP
            IF jsonb_typeof(v_elem) <> 'object' THEN
                RAISE EXCEPTION 'Each ordinary_seat must be a JSON object';
            END IF;

            IF NOT (v_elem ? 'seat_identity') OR jsonb_typeof(v_elem->'seat_identity') <> 'string' OR length(trim(v_elem->>'seat_identity')) = 0 THEN
                RAISE EXCEPTION 'Each ordinary_seat must have a non-empty string seat_identity';
            END IF;

            -- Validate original_price_vnd: required, number, integer, >= 0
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

            -- Validate operator_selling_price_vnd: nullable, if present must be number, integer, >= 0
            v_sell_val := v_elem->'operator_selling_price_vnd';
            IF v_sell_val IS NULL OR jsonb_typeof(v_sell_val) = 'null' THEN
                v_unquoted_count := v_unquoted_count + 1;
            ELSIF jsonb_typeof(v_sell_val) = 'number' THEN
                BEGIN
                    v_sell_int := (v_sell_val #>> '{}')::BIGINT;
                EXCEPTION WHEN OTHERS THEN
                    RAISE EXCEPTION 'ordinary_seat % has non-integer operator_selling_price_vnd %', v_elem->>'seat_identity', v_sell_val;
                END;
                IF v_sell_int < 0 THEN
                    RAISE EXCEPTION 'ordinary_seat % has negative operator_selling_price_vnd %', v_elem->>'seat_identity', v_sell_int;
                END IF;
                v_quoted_count := v_quoted_count + 1;
                v_calc_sell := v_calc_sell + v_sell_int;
            ELSE
                RAISE EXCEPTION 'ordinary_seat % has invalid operator_selling_price_vnd type %', v_elem->>'seat_identity', jsonb_typeof(v_sell_val);
            END IF;
        END LOOP;

        -- 5. Process sweetbox_pairs
        FOR v_elem IN SELECT * FROM jsonb_array_elements(NEW.quote_breakdown_json->'sweetbox_pairs') LOOP
            IF jsonb_typeof(v_elem) <> 'object' THEN
                RAISE EXCEPTION 'Each sweetbox_pair must be a JSON object';
            END IF;

            IF NOT (v_elem ? 'couple_code') OR jsonb_typeof(v_elem->'couple_code') <> 'string' OR length(trim(v_elem->>'couple_code')) = 0 THEN
                RAISE EXCEPTION 'Each sweetbox_pair must have a non-empty string couple_code';
            END IF;

            IF NOT (v_elem ? 'seat_identities') OR jsonb_typeof(v_elem->'seat_identities') <> 'array' OR jsonb_array_length(v_elem->'seat_identities') <> 2 THEN
                RAISE EXCEPTION 'sweetbox_pair % must contain an array seat_identities of exactly 2 items', v_elem->>'couple_code';
            END IF;

            -- Validate original_pair_price_vnd: required, number, integer, >= 0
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

            -- Validate operator_selling_pair_price_vnd: nullable, if present must be number, integer, >= 0
            v_sell_val := v_elem->'operator_selling_pair_price_vnd';
            IF v_sell_val IS NULL OR jsonb_typeof(v_sell_val) = 'null' THEN
                v_unquoted_count := v_unquoted_count + 1;
            ELSIF jsonb_typeof(v_sell_val) = 'number' THEN
                BEGIN
                    v_sell_int := (v_sell_val #>> '{}')::BIGINT;
                EXCEPTION WHEN OTHERS THEN
                    RAISE EXCEPTION 'sweetbox_pair % has non-integer operator_selling_pair_price_vnd %', v_elem->>'couple_code', v_sell_val;
                END;
                IF v_sell_int < 0 THEN
                    RAISE EXCEPTION 'sweetbox_pair % has negative operator_selling_pair_price_vnd %', v_elem->>'couple_code', v_sell_int;
                END IF;
                v_quoted_count := v_quoted_count + 1;
                v_calc_sell := v_calc_sell + v_sell_int;
            ELSE
                RAISE EXCEPTION 'sweetbox_pair % has invalid operator_selling_pair_price_vnd type %', v_elem->>'couple_code', jsonb_typeof(v_sell_val);
            END IF;
        END LOOP;

        -- 6. Check mixture of quoted and unquoted components
        IF v_quoted_count > 0 AND v_unquoted_count > 0 THEN
            RAISE EXCEPTION 'Mixture of quoted and unquoted selling components is not allowed (% quoted, % unquoted)', v_quoted_count, v_unquoted_count;
        END IF;

        -- 7. If top-level selling total is NULL, all components must be unquoted
        IF NEW.operator_selling_total_vnd IS NULL THEN
            IF v_quoted_count > 0 THEN
                RAISE EXCEPTION 'Component selling prices are present while operator_selling_total_vnd is NULL';
            END IF;
        ELSE
            -- 8. If top-level selling total is NOT NULL, all components must be quoted
            IF v_unquoted_count > 0 THEN
                RAISE EXCEPTION 'operator_selling_total_vnd is non-NULL but some components are unquoted';
            END IF;
            -- 9. Check selling total arithmetic
            IF v_calc_sell <> NEW.operator_selling_total_vnd THEN
                RAISE EXCEPTION 'Breakdown selling sum (%) does not match operator_selling_total_vnd (%)', v_calc_sell, NEW.operator_selling_total_vnd;
            END IF;
        END IF;

        -- 10. Check original total arithmetic
        IF v_calc_orig <> NEW.cgv_original_total_vnd THEN
            RAISE EXCEPTION 'Breakdown original sum (%) does not match cgv_original_total_vnd (%)', v_calc_orig, NEW.cgv_original_total_vnd;
        END IF;

        RETURN NEW;
    END;
    $$ LANGUAGE plpgsql;
    """)

    op.execute("""
    CREATE TRIGGER trg_validate_booking_quote_breakdown
    BEFORE INSERT OR UPDATE ON booking_quotes
    FOR EACH ROW
    EXECUTE FUNCTION fn_validate_booking_quote_breakdown();
    """)


def downgrade() -> None:
    """Safely downgrade migration 0007, checking destructive preconditions before any DDL."""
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
