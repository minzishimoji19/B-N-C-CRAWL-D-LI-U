"""Repository for persisted BookingQuoteRecord entities."""

from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from sqlalchemy import String, and_, cast, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.db.models.quote import BookingQuoteRecord


class QuoteRepository:
    """Data access layer for booking quotes."""

    async def create_quote(
        self,
        session: AsyncSession,
        *,
        quote_id: UUID,
        source_snapshot_id: UUID,
        customer_token_hash: str,
        quote_breakdown_json: dict[str, Any],
        cgv_original_total_vnd: int,
        operator_selling_total_vnd: int | None = None,
        comparison_status: str = "UNQUOTED",
        quote_status: str = "DRAFT",
        version_id: int = 1,
        audit_trail_json: list[dict[str, Any]] | None = None,
        operator_id: str | None = None,
        operator_notes: str | None = None,
        expires_at: datetime | None = None,
        created_at: datetime | None = None,
    ) -> BookingQuoteRecord:
        """Insert and flush a new BookingQuoteRecord."""
        record = BookingQuoteRecord(
            id=quote_id,
            source_snapshot_id=source_snapshot_id,
            customer_token_hash=customer_token_hash,
            quote_breakdown_json=quote_breakdown_json,
            cgv_original_total_vnd=cgv_original_total_vnd,
            operator_selling_total_vnd=operator_selling_total_vnd,
            comparison_status=comparison_status,
            quote_status=quote_status,
            version_id=version_id,
            audit_trail_json=audit_trail_json or [],
            operator_id=operator_id,
            operator_notes=operator_notes,
            expires_at=expires_at,
            created_at=created_at or datetime.now(timezone.utc),
            updated_at=created_at or datetime.now(timezone.utc),
        )
        session.add(record)
        await session.flush()
        return record

    async def get_by_id(
        self, session: AsyncSession, quote_id: UUID
    ) -> BookingQuoteRecord | None:
        """Fetch a booking quote by ID without locking."""
        stmt = (
            select(BookingQuoteRecord)
            .options(selectinload(BookingQuoteRecord.source_snapshot))
            .where(BookingQuoteRecord.id == quote_id)
        )
        result = await session.execute(stmt)
        return result.scalar_one_or_none()

    async def get_by_id_for_update(
        self, session: AsyncSession, quote_id: UUID
    ) -> BookingQuoteRecord | None:
        """Fetch a booking quote by ID acquiring an exclusive row lock."""
        stmt = (
            select(BookingQuoteRecord)
            .where(BookingQuoteRecord.id == quote_id)
            .with_for_update()
        )
        result = await session.execute(stmt)
        return result.scalar_one_or_none()

    async def list_quotes(
        self,
        session: AsyncSession,
        *,
        page: int = 1,
        page_size: int = 20,
        status_filter: str | None = None,
        search: str | None = None,
        sort_by: str = "created_at",
        sort_order: str = "desc",
        now: datetime | None = None,
    ) -> tuple[list[BookingQuoteRecord], int]:
        """Fetch a paginated, filtered, and sorted list of booking quotes."""
        current_time = now or datetime.now(timezone.utc)
        filters = []

        if status_filter:
            norm_status = status_filter.strip().upper()
            if norm_status == "EXPIRED":
                filters.append(
                    or_(
                        BookingQuoteRecord.quote_status == "EXPIRED",
                        and_(
                            BookingQuoteRecord.quote_status == "OFFERED",
                            BookingQuoteRecord.expires_at.is_not(None),
                            BookingQuoteRecord.expires_at < current_time,
                        ),
                    )
                )
            elif norm_status == "OFFERED":
                filters.append(
                    and_(
                        BookingQuoteRecord.quote_status == "OFFERED",
                        or_(
                            BookingQuoteRecord.expires_at.is_(None),
                            BookingQuoteRecord.expires_at >= current_time,
                        ),
                    )
                )
            else:
                filters.append(BookingQuoteRecord.quote_status == norm_status)

        if search and search.strip():
            clean = f"%{search.strip()}%"
            filters.append(
                or_(
                    cast(BookingQuoteRecord.id, String).ilike(clean),
                    cast(BookingQuoteRecord.source_snapshot_id, String).ilike(clean),
                    BookingQuoteRecord.operator_id.ilike(clean),
                    BookingQuoteRecord.operator_notes.ilike(clean),
                    cast(BookingQuoteRecord.quote_breakdown_json, String).ilike(clean),
                )
            )

        count_stmt = select(func.count(BookingQuoteRecord.id))
        if filters:
            count_stmt = count_stmt.where(and_(*filters))
        total_items = (await session.execute(count_stmt)).scalar() or 0

        sort_col_map = {
            "created_at": BookingQuoteRecord.created_at,
            "updated_at": BookingQuoteRecord.updated_at,
            "expires_at": BookingQuoteRecord.expires_at,
            "cgv_original_total_vnd": BookingQuoteRecord.cgv_original_total_vnd,
            "operator_selling_total_vnd": BookingQuoteRecord.operator_selling_total_vnd,
            "version_id": BookingQuoteRecord.version_id,
        }
        sort_col = sort_col_map.get(sort_by, BookingQuoteRecord.created_at)
        order_clause = sort_col.asc() if sort_order.lower() == "asc" else sort_col.desc()

        offset = max(0, (page - 1) * page_size)
        query_stmt = (
            select(BookingQuoteRecord)
            .options(selectinload(BookingQuoteRecord.source_snapshot))
            .order_by(order_clause)
            .offset(offset)
            .limit(page_size)
        )
        if filters:
            query_stmt = query_stmt.where(and_(*filters))

        result = await session.execute(query_stmt)
        records = list(result.scalars().all())
        return records, total_items
