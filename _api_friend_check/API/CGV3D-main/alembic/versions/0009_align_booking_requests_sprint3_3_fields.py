"""align booking requests sprint 3.3 lifecycle and evidence fields

Revision ID: 0009_align_booking_requests_sprint3_3_fields
Revises: 0008_create_booking_requests_table
Create Date: 2026-11-26 15:15:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = "0009_align_booking_requests_sprint3_3_fields"
down_revision: Union[str, Sequence[str], None] = "0008_create_booking_requests_table"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add canonical Sprint 3.1/3.3 timestamps, reason codes, evidence refs, and search indexes."""
    op.add_column(
        "booking_requests",
        sa.Column("agreed_comparison_status", sa.String(length=32), nullable=True),
    )
    op.add_column(
        "booking_requests",
        sa.Column("cancellation_reason_code", sa.String(length=64), nullable=True),
    )
    op.add_column(
        "booking_requests",
        sa.Column("payment_evidence_ref", sa.String(length=255), nullable=True),
    )
    op.add_column(
        "booking_requests",
        sa.Column("delivery_evidence_ref", sa.String(length=255), nullable=True),
    )
    op.add_column(
        "booking_requests",
        sa.Column("payment_requested_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "booking_requests",
        sa.Column("fulfilled_at", sa.DateTime(timezone=True), nullable=True),
    )

    op.create_check_constraint(
        "ck_booking_requests_agreed_comparison_valid",
        "booking_requests",
        "agreed_comparison_status IS NULL OR agreed_comparison_status IN "
        "('CHEAPER', 'EQUAL', 'MORE_EXPENSIVE')",
    )
    op.create_check_constraint(
        "ck_booking_requests_reason_code_valid",
        "booking_requests",
        "cancellation_reason_code IS NULL OR cancellation_reason_code IN ("
        "'CUSTOMER_WITHDRAWAL', "
        "'SEATS_UNAVAILABLE_CGV', "
        "'CGV_PRICE_DISCREPANCY', "
        "'CUSTOMER_UNREACHABLE', "
        "'PAYMENT_UNVERIFIED', "
        "'OPERATOR_SLA_TIMEOUT'"
        ")",
    )

    op.create_index(
        "ix_booking_requests_customer_phone",
        "booking_requests",
        ["customer_phone"],
    )
    op.create_index(
        "ix_booking_requests_fulfilling_operator",
        "booking_requests",
        ["fulfilling_operator_id"],
    )
    op.create_index(
        "ix_idempotency_records_endpoint_key",
        "idempotency_records",
        ["endpoint", "idempotency_key"],
    )


def downgrade() -> None:
    """Safely downgrade migration 0009, checking destructive preconditions before any DDL."""
    conn = op.get_bind()
    request_count = (
        conn.execute(sa.text("SELECT count(*) FROM booking_requests")).scalar() or 0
    )
    if request_count > 0:
        raise RuntimeError(
            f"REFUSING DESTRUCTIVE DOWNGRADE: booking_requests table contains {request_count} records. "
            "Downgrading would drop Sprint 3.3 lifecycle and evidence columns on live booking requests."
        )

    op.drop_index("ix_idempotency_records_endpoint_key", table_name="idempotency_records")
    op.drop_index("ix_booking_requests_fulfilling_operator", table_name="booking_requests")
    op.drop_index("ix_booking_requests_customer_phone", table_name="booking_requests")

    op.drop_constraint("ck_booking_requests_reason_code_valid", "booking_requests", type_="check")
    op.drop_constraint(
        "ck_booking_requests_agreed_comparison_valid", "booking_requests", type_="check"
    )

    op.drop_column("booking_requests", "fulfilled_at")
    op.drop_column("booking_requests", "payment_requested_at")
    op.drop_column("booking_requests", "delivery_evidence_ref")
    op.drop_column("booking_requests", "payment_evidence_ref")
    op.drop_column("booking_requests", "cancellation_reason_code")
    op.drop_column("booking_requests", "agreed_comparison_status")
