"""Domain service managing the complete lifecycle of booking quotes."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import secrets
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.db.models.quote import BookingQuoteRecord
from app.integrations.cgv.normalized_models import NormalizedSeatPosition, NormalizedSeatStatus, NormalizedSeatType
from app.schemas.quote import (
    OrdinarySeatBreakdown,
    QuoteBreakdownSchema,
    SweetBoxPairBreakdown,
)
from app.services.quotes.exceptions import (
    QuoteAccessDeniedError,
    QuoteConcurrencyError,
    QuoteExpiredError,
    QuoteInvalidSeatError,
    QuoteNotFoundError,
    QuoteStateError,
    SweetBoxIncompletePairError,
)
from app.services.quotes.repository import QuoteRepository
from app.services.snapshots.repository import SnapshotRepository


@asynccontextmanager
async def _atomic_transaction(session: AsyncSession) -> AsyncIterator[None]:
    """Execute within a transaction or nested savepoint to ensure atomic commits."""
    if session.in_transaction():
        async with session.begin_nested():
            yield
        await session.commit()
    else:
        async with session.begin():
            yield


class QuoteService:
    """Orchestrates quote creation, operator quotation, customer acceptance, and cancellation."""

    def __init__(
        self,
        *,
        settings: Settings | None = None,
        quote_repo: QuoteRepository | None = None,
        snapshot_repo: SnapshotRepository | None = None,
    ) -> None:
        self._settings = settings or get_settings()
        self._quote_repo = quote_repo or QuoteRepository()
        self._snapshot_repo = snapshot_repo or SnapshotRepository()

    @staticmethod
    def generate_capability_token() -> str:
        """Generate a cryptographically secure 256-bit URL-safe capability token."""
        return secrets.token_urlsafe(32)

    @staticmethod
    def hash_capability_token(token: str) -> str:
        """Compute the deterministic SHA-256 hash of a capability token."""
        return hashlib.sha256(token.encode("utf-8")).hexdigest()

    @staticmethod
    def verify_capability_token(token: str, token_hash: str) -> bool:
        """Verify a capability token against a stored hash in constant time."""
        provided_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
        return hmac.compare_digest(provided_hash, token_hash)

    async def create_quote(
        self,
        session: AsyncSession,
        *,
        source_snapshot_id: UUID,
        seat_identities: list[str],
        now: datetime | None = None,
    ) -> tuple[BookingQuoteRecord, str]:
        """Initiate a DRAFT booking quote with server-calculated original totals."""
        if not seat_identities:
            raise QuoteInvalidSeatError("At least one seat must be selected.")

        source_snapshot = await self._snapshot_repo.get_source_snapshot(
            session, source_snapshot_id
        )
        if source_snapshot is None:
            raise QuoteInvalidSeatError(
                f"CGV source snapshot {source_snapshot_id} not found."
            )

        # Build lookup of all valid, non-placeholder seats in source snapshot
        available_seats: dict[str, NormalizedSeatPosition] = {}
        for row in source_snapshot.seatmap.rows:
            for pos in row.positions:
                if not pos.is_placeholder and pos.seat_id and pos.seat_id.strip():
                    available_seats[pos.seat_id.strip()] = pos

        # Validate duplicate requested seat identities
        seen_requested: set[str] = set()
        for s_id in seat_identities:
            clean_id = s_id.strip()
            if clean_id in seen_requested:
                raise QuoteInvalidSeatError(f"Duplicate seat identity in selection: {clean_id}")
            seen_requested.add(clean_id)

        # Validate all seats exist and are selectable in snapshot
        selected_seat_objs: list[NormalizedSeatPosition] = []
        for s_id in seat_identities:
            clean_id = s_id.strip()
            seat_pos = available_seats.get(clean_id)
            if seat_pos is None:
                raise QuoteInvalidSeatError(
                    f"Seat {clean_id} not found or is a placeholder in snapshot {source_snapshot_id}."
                )
            if seat_pos.status != NormalizedSeatStatus.AVAILABLE:
                raise QuoteInvalidSeatError(
                    f"Seat {clean_id} is not AVAILABLE (status: {seat_pos.status})."
                )
            if seat_pos.original_price is None or seat_pos.original_price < 0:
                raise QuoteInvalidSeatError(
                    f"Seat {clean_id} has invalid or negative original_price: {seat_pos.original_price}"
                )
            selected_seat_objs.append(seat_pos)

        # Separate ordinary vs sweetbox seats
        ordinary_seats: list[OrdinarySeatBreakdown] = []
        sweetbox_seats_by_code: dict[str, list[NormalizedSeatPosition]] = {}

        for seat_pos in selected_seat_objs:
            if seat_pos.seat_type == NormalizedSeatType.SWEET_BOX and seat_pos.couple_code:
                code = seat_pos.couple_code.strip()
                sweetbox_seats_by_code.setdefault(code, []).append(seat_pos)
            else:
                ordinary_seats.append(
                    OrdinarySeatBreakdown(
                        seat_identity=seat_pos.seat_id.strip(),
                        original_price_vnd=seat_pos.original_price,
                        operator_selling_price_vnd=None,
                    )
                )

        # Also find all seats in snapshot belonging to any selected couple_code to verify atomic pair selection
        all_snapshot_sweetbox: dict[str, list[NormalizedSeatPosition]] = {}
        for seat_pos in available_seats.values():
            if seat_pos.seat_type == NormalizedSeatType.SWEET_BOX and seat_pos.couple_code:
                all_snapshot_sweetbox.setdefault(seat_pos.couple_code.strip(), []).append(seat_pos)

        sweetbox_pairs: list[SweetBoxPairBreakdown] = []
        for code, group in sweetbox_seats_by_code.items():
            snapshot_pair_seats = all_snapshot_sweetbox.get(code, [])
            if len(group) != 2 or len(snapshot_pair_seats) != 2:
                raise SweetBoxIncompletePairError(
                    f"Sweet Box pair {code} must be selected atomically (selected {len(group)} of {len(snapshot_pair_seats)} seats)."
                )

            first_seat, second_seat = group[0], group[1]
            # Authoritative raw pair price: use source_price if valid, else real_price * 2 or original_price * 2
            raw_pair_price = (
                first_seat.source_price
                if first_seat.source_price is not None and first_seat.source_price > 0
                else (first_seat.original_price + second_seat.original_price)
            )

            sweetbox_pairs.append(
                SweetBoxPairBreakdown(
                    couple_code=code,
                    seat_identities=(first_seat.seat_id.strip(), second_seat.seat_id.strip()),
                    original_pair_price_vnd=raw_pair_price,
                    operator_selling_pair_price_vnd=None,
                )
            )

        breakdown = QuoteBreakdownSchema(
            ordinary_seats=tuple(ordinary_seats),
            sweetbox_pairs=tuple(sweetbox_pairs),
        )

        cgv_original_total = breakdown.calculated_original_total

        # Generate 256-bit capability token
        raw_token = secrets.token_urlsafe(32)
        customer_token_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()

        created_dt = now or datetime.now(timezone.utc)
        quote_id = uuid4()

        audit_entry = {
            "version_id": 1,
            "timestamp": created_dt.isoformat(),
            "action": "CREATED",
            "principal": "CUSTOMER_CAPABILITY",
            "cgv_original_total_vnd": cgv_original_total,
        }

        async with _atomic_transaction(session):
            quote_record = await self._quote_repo.create_quote(
                session,
                quote_id=quote_id,
                source_snapshot_id=source_snapshot_id,
                customer_token_hash=customer_token_hash,
                quote_breakdown_json=breakdown.model_dump(mode="json"),
                cgv_original_total_vnd=cgv_original_total,
                operator_selling_total_vnd=None,
                comparison_status="UNQUOTED",
                quote_status="DRAFT",
                version_id=1,
                audit_trail_json=[audit_entry],
                operator_id=None,
                operator_notes=None,
                expires_at=None,
                created_at=created_dt,
            )

        return quote_record, raw_token

    async def update_price(
        self,
        session: AsyncSession,
        *,
        quote_id: UUID,
        ordinary_seat_prices: dict[str, int],
        sweetbox_pair_prices: dict[str, int],
        operator_notes: str | None = None,
        operator_principal: str = "ADMIN_API_CLIENT",
        expected_version_id: int | None = None,
        now: datetime | None = None,
    ) -> BookingQuoteRecord:
        """Operator quotes selling prices for all components in the quote."""
        async with _atomic_transaction(session):
            quote = await self._quote_repo.get_by_id_for_update(session, quote_id)
            if quote is None:
                raise QuoteNotFoundError(f"Booking quote {quote_id} not found.")

            if expected_version_id is not None and quote.version_id != expected_version_id:
                raise QuoteConcurrencyError("Quote was revised concurrently. Please refresh before updating.")

            if quote.quote_status == "ACCEPTED":
                raise QuoteStateError("Cannot modify price of an already accepted quote.")
            if quote.quote_status == "CANCELLED":
                raise QuoteStateError("Cannot modify price of a cancelled quote.")

            # Re-construct breakdown from persisted JSON
            raw_breakdown = quote.quote_breakdown_json
            existing_ord = raw_breakdown.get("ordinary_seats", [])
            existing_sb = raw_breakdown.get("sweetbox_pairs", [])

            updated_ord: list[OrdinarySeatBreakdown] = []
            for item in existing_ord:
                s_id = item["seat_identity"]
                if s_id not in ordinary_seat_prices:
                    raise QuoteInvalidSeatError(
                        f"Missing selling price for ordinary seat: {s_id}"
                    )
                selling_price = ordinary_seat_prices[s_id]
                if selling_price < 0:
                    raise QuoteInvalidSeatError(f"Selling price cannot be negative: {s_id}")
                updated_ord.append(
                    OrdinarySeatBreakdown(
                        seat_identity=s_id,
                        original_price_vnd=item["original_price_vnd"],
                        operator_selling_price_vnd=selling_price,
                    )
                )

            updated_sb: list[SweetBoxPairBreakdown] = []
            for item in existing_sb:
                code = item["couple_code"]
                if code not in sweetbox_pair_prices:
                    raise QuoteInvalidSeatError(
                        f"Missing selling pair price for Sweet Box pair: {code}"
                    )
                selling_pair_price = sweetbox_pair_prices[code]
                if selling_pair_price < 0:
                    raise QuoteInvalidSeatError(
                        f"Selling pair price cannot be negative: {code}"
                    )
                updated_sb.append(
                    SweetBoxPairBreakdown(
                        couple_code=code,
                        seat_identities=tuple(item["seat_identities"]),
                        original_pair_price_vnd=item["original_pair_price_vnd"],
                        operator_selling_pair_price_vnd=selling_pair_price,
                    )
                )

            new_breakdown = QuoteBreakdownSchema(
                ordinary_seats=tuple(updated_ord),
                sweetbox_pairs=tuple(updated_sb),
            )

            new_selling_total = new_breakdown.calculated_selling_total
            if new_selling_total is None:
                raise QuoteInvalidSeatError("Failed to calculate total selling price.")

            if new_selling_total < quote.cgv_original_total_vnd:
                comparison_status = "CHEAPER"
            elif new_selling_total == quote.cgv_original_total_vnd:
                comparison_status = "EQUAL"
            else:
                comparison_status = "MORE_EXPENSIVE"

            current_time = now or datetime.now(timezone.utc)
            expires_at = current_time + timedelta(minutes=self._settings.QUOTE_OFFER_TTL_MINUTES)

            quote.version_id += 1
            old_total = quote.operator_selling_total_vnd
            quote.operator_selling_total_vnd = new_selling_total
            quote.quote_breakdown_json = new_breakdown.model_dump(mode="json")
            quote.comparison_status = comparison_status
            quote.quote_status = "OFFERED"
            quote.operator_id = operator_principal
            quote.operator_notes = operator_notes
            quote.updated_at = current_time
            quote.expires_at = expires_at

            audit_entry = {
                "version_id": quote.version_id,
                "timestamp": current_time.isoformat(),
                "action": "PRICE_OFFERED",
                "old_selling_total_vnd": old_total,
                "new_selling_total_vnd": new_selling_total,
                "principal": operator_principal,
                "operator_notes": operator_notes,
            }
            quote.audit_trail_json = list(quote.audit_trail_json) + [audit_entry]

            await session.flush()
        return quote

    async def accept_quote(
        self,
        session: AsyncSession,
        *,
        quote_id: UUID,
        expected_version_id: int,
        raw_token: str,
        now: datetime | None = None,
    ) -> BookingQuoteRecord:
        """Customer accepts an offered quote after verifying capability token and concurrency version."""
        async with _atomic_transaction(session):
            quote = await self._quote_repo.get_by_id_for_update(session, quote_id)
            if quote is None:
                raise QuoteNotFoundError(f"Booking quote {quote_id} not found.")

            # Constant-time token verification
            provided_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
            if not hmac.compare_digest(provided_hash, quote.customer_token_hash):
                raise QuoteAccessDeniedError("Invalid customer capability token.")

            if quote.quote_status == "ACCEPTED":
                raise QuoteStateError("Quote is already accepted.")
            if quote.quote_status == "CANCELLED":
                raise QuoteStateError("Cannot accept a cancelled quote.")
            if quote.quote_status != "OFFERED":
                raise QuoteStateError("Quote is in DRAFT state and has not been offered a price by an operator.")

            current_time = now or datetime.now(timezone.utc)
            if quote.expires_at is not None and current_time > quote.expires_at:
                raise QuoteExpiredError("Báo giá đã hết hạn. Vui lòng liên hệ tư vấn viên để nhận báo giá mới.")

            if quote.version_id != expected_version_id:
                raise QuoteConcurrencyError("Báo giá vừa được cập nhật. Vui lòng xem lại giá mới trước khi chấp nhận.")

            quote.quote_status = "ACCEPTED"
            quote.updated_at = current_time

            audit_entry = {
                "version_id": quote.version_id,
                "timestamp": current_time.isoformat(),
                "action": "ACCEPTED",
                "principal": "CUSTOMER_CAPABILITY",
            }
            quote.audit_trail_json = list(quote.audit_trail_json) + [audit_entry]

            await session.flush()
        return quote

    async def cancel_quote(
        self,
        session: AsyncSession,
        *,
        quote_id: UUID,
        raw_token: str | None = None,
        is_admin: bool = False,
        reason: str | None = None,
        now: datetime | None = None,
    ) -> BookingQuoteRecord:
        """Cancel a DRAFT or OFFERED quote."""
        async with _atomic_transaction(session):
            quote = await self._quote_repo.get_by_id_for_update(session, quote_id)
            if quote is None:
                raise QuoteNotFoundError(f"Booking quote {quote_id} not found.")

            if not is_admin:
                if not raw_token:
                    raise QuoteAccessDeniedError("Access token required.")
                provided_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
                if not hmac.compare_digest(provided_hash, quote.customer_token_hash):
                    raise QuoteAccessDeniedError("Invalid customer capability token.")

            if quote.quote_status == "ACCEPTED":
                raise QuoteStateError("Accepted quotes cannot be cancelled.")
            if quote.quote_status == "CANCELLED":
                raise QuoteStateError("Quote is already cancelled.")

            current_time = now or datetime.now(timezone.utc)
            quote.quote_status = "CANCELLED"
            quote.updated_at = current_time

            principal = "ADMIN_API_CLIENT" if is_admin else "CUSTOMER_CAPABILITY"
            audit_entry = {
                "version_id": quote.version_id,
                "timestamp": current_time.isoformat(),
                "action": "CANCELLED",
                "principal": principal,
                "reason": reason,
            }
            quote.audit_trail_json = list(quote.audit_trail_json) + [audit_entry]

            await session.flush()
        return quote

    async def get_quote(
        self,
        session: AsyncSession,
        *,
        quote_id: UUID,
        raw_token: str | None = None,
        is_admin: bool = False,
        now: datetime | None = None,
    ) -> tuple[BookingQuoteRecord, bool]:
        """Fetch a booking quote with dynamic expiration projection."""
        quote = await self._quote_repo.get_by_id(session, quote_id)
        if quote is None:
            raise QuoteNotFoundError(f"Booking quote {quote_id} not found.")

        if not is_admin:
            if not raw_token:
                raise QuoteAccessDeniedError("Access token required.")
            provided_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
            if not hmac.compare_digest(provided_hash, quote.customer_token_hash):
                raise QuoteAccessDeniedError("Invalid customer capability token.")

        current_time = now or datetime.now(timezone.utc)
        is_expired = bool(
            quote.quote_status == "OFFERED"
            and quote.expires_at is not None
            and current_time > quote.expires_at
        )

        return quote, is_expired

    async def list_quotes_admin(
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
    ) -> tuple[list[tuple[BookingQuoteRecord, bool]], int]:
        """Fetch a paginated list of quotes for admin operators with dynamic expiration."""
        current_time = now or datetime.now(timezone.utc)
        records, total_items = await self._quote_repo.list_quotes(
            session,
            page=page,
            page_size=page_size,
            status_filter=status_filter,
            search=search,
            sort_by=sort_by,
            sort_order=sort_order,
            now=current_time,
        )
        items_with_expiry = []
        for rec in records:
            is_expired = bool(
                rec.quote_status == "OFFERED"
                and rec.expires_at is not None
                and current_time > rec.expires_at
            )
            items_with_expiry.append((rec, is_expired))
        return items_with_expiry, total_items

    async def get_quote_admin(
        self,
        session: AsyncSession,
        *,
        quote_id: UUID,
        now: datetime | None = None,
    ) -> tuple[BookingQuoteRecord, bool]:
        """Fetch a quote for admin operators without token verification."""
        return await self.get_quote(session, quote_id=quote_id, is_admin=True, now=now)

