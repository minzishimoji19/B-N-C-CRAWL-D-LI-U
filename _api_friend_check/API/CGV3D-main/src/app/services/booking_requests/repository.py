"""Data access repository for BookingRequestRecord and IdempotencyRecord entities."""

from datetime import datetime, timedelta, timezone
import hashlib
from typing import Any
from uuid import UUID

from sqlalchemy import String, and_, cast, delete, func, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.config import Settings
from app.db.models.booking_request import BookingRequestRecord, IdempotencyRecord


class BookingRequestRepository:
    """Persistence operations for booking requests and idempotency records."""

    async def create_request(
        self,
        session: AsyncSession,
        *,
        request_id: UUID,
        booking_quote_id: UUID,
        source_snapshot_id: UUID,
        request_status: str,
        customer_name: str,
        customer_phone: str,
        customer_email: str | None,
        customer_notes: str | None,
        customer_request_secret_hash: str,
        customer_access_secret_hash: str,
        agreed_cgv_original_total_vnd: int,
        agreed_operator_selling_total_vnd: int,
        agreed_comparison_status: str,
        agreed_breakdown_json: dict[str, Any],
        audit_trail_json: list[dict[str, Any]],
        claim_deadline_at: datetime,
        created_at: datetime,
    ) -> BookingRequestRecord:
        """Insert and flush a new BookingRequestRecord."""
        record = BookingRequestRecord(
            id=request_id,
            booking_quote_id=booking_quote_id,
            source_snapshot_id=source_snapshot_id,
            request_status=request_status,
            customer_name=customer_name,
            customer_phone=customer_phone,
            customer_email=customer_email,
            customer_notes=customer_notes,
            customer_request_secret_hash=customer_request_secret_hash,
            customer_access_secret_hash=customer_access_secret_hash,
            agreed_cgv_original_total_vnd=agreed_cgv_original_total_vnd,
            agreed_operator_selling_total_vnd=agreed_operator_selling_total_vnd,
            agreed_comparison_status=agreed_comparison_status,
            agreed_breakdown_json=agreed_breakdown_json,
            audit_trail_json=audit_trail_json,
            version_id=1,
            claim_deadline_at=claim_deadline_at,
            created_at=created_at,
            updated_at=created_at,
        )
        session.add(record)
        await session.flush()
        return record

    async def get_by_id(
        self, session: AsyncSession, request_id: UUID
    ) -> BookingRequestRecord | None:
        """Fetch a booking request by ID with eager snapshot and quote relationships."""
        stmt = (
            select(BookingRequestRecord)
            .options(
                selectinload(BookingRequestRecord.source_snapshot),
                selectinload(BookingRequestRecord.booking_quote),
            )
            .where(BookingRequestRecord.id == request_id)
        )
        result = await session.execute(stmt)
        return result.scalar_one_or_none()

    async def get_by_id_for_update(
        self, session: AsyncSession, request_id: UUID
    ) -> BookingRequestRecord | None:
        """Fetch a booking request by ID acquiring an exclusive row-level FOR UPDATE lock."""
        stmt = (
            select(BookingRequestRecord)
            .options(
                selectinload(BookingRequestRecord.source_snapshot),
                selectinload(BookingRequestRecord.booking_quote),
            )
            .where(BookingRequestRecord.id == request_id)
            .with_for_update()
        )
        result = await session.execute(stmt)
        return result.scalar_one_or_none()

    async def get_by_quote_id(
        self, session: AsyncSession, quote_id: UUID
    ) -> BookingRequestRecord | None:
        """Fetch the booking request associated with a parent quote ID."""
        stmt = (
            select(BookingRequestRecord)
            .options(
                selectinload(BookingRequestRecord.source_snapshot),
                selectinload(BookingRequestRecord.booking_quote),
            )
            .where(BookingRequestRecord.booking_quote_id == quote_id)
        )
        result = await session.execute(stmt)
        return result.scalar_one_or_none()

    async def list_requests(
        self,
        session: AsyncSession,
        *,
        settings: Settings,
        page: int = 1,
        page_size: int = 20,
        status_filter: str | None = None,
        is_overdue: bool | None = None,
        search: str | None = None,
        sort_by: str = "created_at",
        sort_order: str = "desc",
        now: datetime | None = None,
    ) -> tuple[list[BookingRequestRecord], int]:
        """Fetch a paginated, filtered, and sorted list of booking requests for operators."""
        current_time = now or datetime.now(timezone.utc)
        filters = []

        if status_filter:
            filters.append(BookingRequestRecord.request_status == status_filter.strip().upper())

        if is_overdue is not None:
            claim_cutoff = current_time - timedelta(minutes=settings.CLAIM_SLA_MINUTES)
            verif_cutoff = current_time - timedelta(minutes=settings.VERIFICATION_SLA_MINUTES)
            pay_cutoff = current_time - timedelta(minutes=settings.PAYMENT_SLA_MINUTES)
            fulf_cutoff = current_time - timedelta(minutes=settings.FULFILLMENT_SLA_MINUTES)

            claim_overdue_expr = and_(
                BookingRequestRecord.request_status == "PENDING_REVIEW",
                or_(
                    and_(
                        BookingRequestRecord.claim_deadline_at.is_not(None),
                        BookingRequestRecord.claim_deadline_at < current_time,
                    ),
                    and_(
                        BookingRequestRecord.claim_deadline_at.is_(None),
                        BookingRequestRecord.created_at < claim_cutoff,
                    ),
                ),
            )
            verif_overdue_expr = and_(
                BookingRequestRecord.request_status == "UNDER_VERIFICATION",
                or_(
                    and_(
                        BookingRequestRecord.verification_deadline_at.is_not(None),
                        BookingRequestRecord.verification_deadline_at < current_time,
                    ),
                    and_(
                        BookingRequestRecord.verification_deadline_at.is_(None),
                        BookingRequestRecord.claimed_at.is_not(None),
                        BookingRequestRecord.claimed_at < verif_cutoff,
                    ),
                ),
            )
            pay_overdue_expr = and_(
                BookingRequestRecord.request_status == "AWAITING_CUSTOMER_PAYMENT",
                BookingRequestRecord.payment_confirmed_at.is_(None),
                or_(
                    and_(
                        BookingRequestRecord.payment_deadline_at.is_not(None),
                        BookingRequestRecord.payment_deadline_at < current_time,
                    ),
                    and_(
                        BookingRequestRecord.payment_deadline_at.is_(None),
                        BookingRequestRecord.payment_requested_at.is_not(None),
                        BookingRequestRecord.payment_requested_at < pay_cutoff,
                    ),
                ),
            )
            fulf_overdue_expr = and_(
                BookingRequestRecord.request_status == "AWAITING_CUSTOMER_PAYMENT",
                BookingRequestRecord.payment_confirmed_at.is_not(None),
                or_(
                    and_(
                        BookingRequestRecord.fulfillment_deadline_at.is_not(None),
                        BookingRequestRecord.fulfillment_deadline_at < current_time,
                    ),
                    and_(
                        BookingRequestRecord.fulfillment_deadline_at.is_(None),
                        BookingRequestRecord.payment_confirmed_at < fulf_cutoff,
                    ),
                ),
            )
            any_overdue_expr = or_(
                claim_overdue_expr,
                verif_overdue_expr,
                pay_overdue_expr,
                fulf_overdue_expr,
            )
            if is_overdue:
                filters.append(any_overdue_expr)
            else:
                filters.append(~any_overdue_expr)

        if search and search.strip():
            clean = f"%{search.strip()}%"
            filters.append(
                or_(
                    cast(BookingRequestRecord.id, String).ilike(clean),
                    cast(BookingRequestRecord.booking_quote_id, String).ilike(clean),
                    BookingRequestRecord.customer_name.ilike(clean),
                    BookingRequestRecord.customer_phone.ilike(clean),
                    BookingRequestRecord.cgv_booking_ref.ilike(clean),
                    BookingRequestRecord.assigned_operator_id.ilike(clean),
                    cast(BookingRequestRecord.agreed_breakdown_json, String).ilike(clean),
                )
            )

        count_stmt = select(func.count(BookingRequestRecord.id))
        if filters:
            count_stmt = count_stmt.where(and_(*filters))
        total_items = (await session.execute(count_stmt)).scalar() or 0

        sort_col_map = {
            "created_at": BookingRequestRecord.created_at,
            "updated_at": BookingRequestRecord.updated_at,
            "selling_total": BookingRequestRecord.agreed_operator_selling_total_vnd,
            "agreed_operator_selling_total_vnd": BookingRequestRecord.agreed_operator_selling_total_vnd,
        }
        sort_col = sort_col_map.get(sort_by, BookingRequestRecord.created_at)
        order_clause = sort_col.asc() if sort_order.lower() == "asc" else sort_col.desc()

        offset = max(0, (page - 1) * page_size)
        query_stmt = (
            select(BookingRequestRecord)
            .options(selectinload(BookingRequestRecord.source_snapshot))
            .order_by(order_clause)
            .offset(offset)
            .limit(page_size)
        )
        if filters:
            query_stmt = query_stmt.where(and_(*filters))

        result = await session.execute(query_stmt)
        records = list(result.scalars().all())
        return records, total_items

    # -------------------------------------------------------------------------
    # Idempotency Persistence Operations
    # -------------------------------------------------------------------------

    async def acquire_idempotency_advisory_lock(
        self, session: AsyncSession, *, endpoint: str, idempotency_key: str
    ) -> None:
        """Acquire a transaction-scoped PostgreSQL 64-bit advisory lock for (endpoint, idempotency_key)."""
        digest = hashlib.sha256(f"idemp:{endpoint}:{idempotency_key}".encode("utf-8")).digest()
        lock_id = int.from_bytes(digest[:8], byteorder="big", signed=True)
        await session.execute(text("SELECT pg_advisory_xact_lock(:lock_id)"), {"lock_id": lock_id})

    async def get_latest_idempotency_record(
        self, session: AsyncSession, *, endpoint: str, idempotency_key: str
    ) -> IdempotencyRecord | None:
        """Retrieve the most recent IdempotencyRecord for (endpoint, idempotency_key)."""
        stmt = (
            select(IdempotencyRecord)
            .where(
                IdempotencyRecord.endpoint == endpoint,
                IdempotencyRecord.idempotency_key == idempotency_key,
            )
            .order_by(IdempotencyRecord.created_at.desc())
            .limit(1)
        )
        result = await session.execute(stmt)
        return result.scalar_one_or_none()

    async def get_idempotency_by_fingerprint(
        self, session: AsyncSession, *, request_fingerprint: str
    ) -> IdempotencyRecord | None:
        """Retrieve an IdempotencyRecord by exact composite request_fingerprint."""
        stmt = select(IdempotencyRecord).where(
            IdempotencyRecord.request_fingerprint == request_fingerprint
        )
        result = await session.execute(stmt)
        return result.scalar_one_or_none()

    async def delete_idempotency_record(
        self, session: AsyncSession, record_id: UUID
    ) -> None:
        """Delete an expired IdempotencyRecord so stale encrypted secrets are purged."""
        await session.execute(
            delete(IdempotencyRecord).where(IdempotencyRecord.id == record_id)
        )
        await session.flush()

    async def create_idempotency_record(
        self,
        session: AsyncSession,
        *,
        request_fingerprint: str,
        idempotency_key: str,
        endpoint: str,
        booking_quote_id: UUID,
        booking_request_id: UUID,
        response_status_code: int,
        encrypted_response_payload: bytes,
        encryption_nonce: bytes,
        auth_tag: bytes,
        key_derivation_salt: bytes,
        created_at: datetime,
        expires_at: datetime,
    ) -> IdempotencyRecord:
        """Persist an AES-256-GCM encrypted idempotency replay record."""
        record = IdempotencyRecord(
            request_fingerprint=request_fingerprint,
            idempotency_key=idempotency_key,
            endpoint=endpoint,
            booking_quote_id=booking_quote_id,
            booking_request_id=booking_request_id,
            response_status_code=response_status_code,
            encrypted_response_payload=encrypted_response_payload,
            encryption_nonce=encryption_nonce,
            auth_tag=auth_tag,
            key_derivation_salt=key_derivation_salt,
            created_at=created_at,
            expires_at=expires_at,
        )
        session.add(record)
        await session.flush()
        return record
