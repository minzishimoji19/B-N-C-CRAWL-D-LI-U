"""Customer-facing domain service for BookingRequest creation, retrieval, and cancellation."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
import copy
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.crypto import generate_secure_token, hash_token, verify_token_hash
from app.db.models.booking_request import BookingRequestRecord
from app.schemas.booking_request import (
    AgreedPricingDTO,
    BookingRequestCreateRequest,
    BookingRequestReasonCode,
    BookingRequestSnapshotContextDTO,
    BookingRequestStatus,
    CustomerBookingRequestCreatedDTO,
    CustomerBookingRequestDTO,
    CustomerContactDTO,
)
from app.schemas.quote import QuoteBreakdownSchema
from app.services.booking_requests.audit_service import BookingRequestAuditService
from app.services.booking_requests.exceptions import (
    BookingRequestAccessDeniedError,
    BookingRequestNotFoundError,
    BookingRequestValidationError,
    IdempotencyExpiredError,
)
from app.services.booking_requests.idempotency_service import (
    BookingRequestIdempotencyService,
)
from app.services.booking_requests.repository import BookingRequestRepository
from app.services.booking_requests.state_machine import (
    BookingRequestStateMachineService,
)
from app.services.quotes.exceptions import (
    QuoteAccessDeniedError,
    QuoteConcurrencyError,
    QuoteExpiredError,
    QuoteNotFoundError,
    QuoteStateError,
)
from app.services.quotes.repository import QuoteRepository


@asynccontextmanager
async def _atomic_transaction(session: AsyncSession) -> AsyncIterator[None]:
    """Execute within a transaction or nested savepoint and commit atomically."""
    if session.in_transaction():
        async with session.begin_nested():
            yield
        await session.commit()
    else:
        async with session.begin():
            yield


def build_snapshot_context_dto(
    record: BookingRequestRecord,
) -> BookingRequestSnapshotContextDTO | None:
    """Build snapshot context DTO if source_snapshot relationship is loaded."""
    snapshot = getattr(record, "source_snapshot", None)
    if snapshot is None:
        return None
    return BookingRequestSnapshotContextDTO(
        source_snapshot_id=snapshot.id,
        cinema_id=snapshot.cinema_id,
        session_id=snapshot.session_id,
        show_date=snapshot.show_date,
        retrieved_at=snapshot.retrieved_at,
    )


def build_agreed_pricing_dto(record: BookingRequestRecord) -> AgreedPricingDTO:
    """Build immutable AgreedPricingDTO from persisted BookingRequestRecord columns."""
    breakdown = QuoteBreakdownSchema.model_validate(record.agreed_breakdown_json)
    diff_vnd = record.agreed_operator_selling_total_vnd - record.agreed_cgv_original_total_vnd
    if record.agreed_comparison_status in ("CHEAPER", "EQUAL", "MORE_EXPENSIVE"):
        comp_status = record.agreed_comparison_status
    elif diff_vnd < 0:
        comp_status = "CHEAPER"
    elif diff_vnd == 0:
        comp_status = "EQUAL"
    else:
        comp_status = "MORE_EXPENSIVE"
    return AgreedPricingDTO(
        cgv_original_total_vnd=record.agreed_cgv_original_total_vnd,
        operator_selling_total_vnd=record.agreed_operator_selling_total_vnd,
        price_difference_vnd=diff_vnd,
        comparison_status=comp_status,  # type: ignore[arg-type]
        breakdown=breakdown,
    )


def build_customer_dto(record: BookingRequestRecord) -> CustomerBookingRequestDTO:
    """Transform BookingRequestRecord into customer-safe DTO (strictly excluding internal fields)."""
    return CustomerBookingRequestDTO(
        request_id=record.id,
        booking_quote_id=record.booking_quote_id,
        source_snapshot_id=record.source_snapshot_id,
        request_status=BookingRequestStatus(record.request_status),
        is_payment_confirmed=record.payment_confirmed_at is not None,
        agreed_pricing=build_agreed_pricing_dto(record),
        customer_contact=CustomerContactDTO(
            customer_name=record.customer_name,
            customer_phone=record.customer_phone,
            customer_email=record.customer_email,
            customer_notes=record.customer_notes,
        ),
        snapshot_context=build_snapshot_context_dto(record),
        operator_public_notes=record.operator_public_notes,
        cancellation_reason_code=(
            BookingRequestReasonCode(record.cancellation_reason_code)
            if record.cancellation_reason_code
            else None
        ),
        cgv_booking_ref=record.cgv_booking_ref,
        ticket_delivery_method=(
            record.ticket_delivery_method  # type: ignore[arg-type]
            if record.ticket_delivery_method
            else None
        ),
        ticket_delivery_at=record.ticket_delivery_at,
        created_at=record.created_at,
        payment_requested_at=record.payment_requested_at,
        fulfilled_at=record.fulfilled_at,
        closed_at=record.closed_at,
        updated_at=record.updated_at,
        version_id=record.version_id,
    )


class BookingRequestService:
    """Orchestrates customer BookingRequest creation, token-authenticated retrieval, and cancellation."""

    CREATE_ENDPOINT = "/api/v1/booking-requests"

    def __init__(
        self,
        *,
        settings: Settings | None = None,
        request_repo: BookingRequestRepository | None = None,
        quote_repo: QuoteRepository | None = None,
        state_machine: BookingRequestStateMachineService | None = None,
        audit_service: BookingRequestAuditService | None = None,
        idempotency_service: BookingRequestIdempotencyService | None = None,
    ) -> None:
        self._settings = settings or get_settings()
        self._request_repo = request_repo or BookingRequestRepository()
        self._quote_repo = quote_repo or QuoteRepository()
        self._state_machine = state_machine or BookingRequestStateMachineService()
        self._audit = audit_service or BookingRequestAuditService()
        self._idempotency = idempotency_service or BookingRequestIdempotencyService(
            settings=self._settings, repo=self._request_repo
        )

    @staticmethod
    def generate_customer_access_secret() -> str:
        """Generate a cryptographically secure 256-bit URL-safe customer access secret."""
        return generate_secure_token(prefix="cbr_sec_", nbytes=32)

    async def create_booking_request(
        self,
        session: AsyncSession,
        *,
        payload: BookingRequestCreateRequest,
        raw_quote_token: str | None,
        raw_idempotency_key: str | None,
        endpoint: str = CREATE_ENDPOINT,
        now: datetime | None = None,
    ) -> tuple[CustomerBookingRequestCreatedDTO, bool]:
        """Atomically accept an OFFERED BookingQuote and create a BookingRequest with idempotent replay.

        Returns:
            (dto, is_replay) where is_replay=True indicates an idempotent cache hit within TTL.
        """
        if not raw_quote_token or not raw_quote_token.strip():
            raise QuoteAccessDeniedError("X-Quote-Token header is required.")
        clean_quote_token = raw_quote_token.strip()
        clean_idemp_key = self._idempotency.validate_idempotency_key(raw_idempotency_key)

        current_time = now or datetime.now(timezone.utc)
        canonical_payload_dict: dict[str, Any] = payload.model_dump(mode="json")

        expired_error: IdempotencyExpiredError | None = None
        result_dto: CustomerBookingRequestCreatedDTO | None = None
        is_replay_flag = False

        async with _atomic_transaction(session):
            # 1. Acquire advisory lock for (endpoint, idempotency_key) and check replay cache
            try:
                lookup = await self._idempotency.acquire_and_inspect(
                    session,
                    method="POST",
                    endpoint=endpoint,
                    idempotency_key=clean_idemp_key,
                    quote_id=payload.quote_id,
                    raw_quote_token=clean_quote_token,
                    canonical_payload_dict=canonical_payload_dict,
                    now=current_time,
                )
            except IdempotencyExpiredError as exc:
                # Exit transaction cleanly so deletion of the expired secret commits to DB
                expired_error = exc
                lookup = None

            if expired_error is None and lookup is not None:
                if lookup.is_replay and lookup.replayed_payload is not None:
                    result_dto = CustomerBookingRequestCreatedDTO.model_validate(
                        lookup.replayed_payload
                    )
                    is_replay_flag = True
                else:
                    # 2. Lock parent quote FOR UPDATE to prevent concurrent acceptance races
                    quote = await self._quote_repo.get_by_id_for_update(
                        session, payload.quote_id
                    )
                    if quote is None:
                        raise QuoteNotFoundError(
                            f"Booking quote {payload.quote_id} not found."
                        )

                    # 3. Verify customer capability token in constant time
                    if not verify_token_hash(
                        clean_quote_token, quote.customer_token_hash
                    ):
                        raise QuoteAccessDeniedError(
                            "Invalid X-Quote-Token for the specified quote."
                        )

                    # 4. Validate quote eligibility (must be OFFERED, unexpired, and matching version)
                    if quote.quote_status == "ACCEPTED":
                        raise QuoteStateError("Quote has already been accepted.")
                    if quote.quote_status == "CANCELLED":
                        raise QuoteStateError(
                            "Cannot create booking request from a cancelled quote."
                        )
                    if quote.quote_status != "OFFERED":
                        raise QuoteStateError(
                            f"Quote is in '{quote.quote_status}' state; only OFFERED quotes can be accepted."
                        )

                    if quote.expires_at is not None and current_time > quote.expires_at:
                        raise QuoteExpiredError(
                            "Quote has expired. Please request an updated quotation from the operator."
                        )

                    if quote.version_id != payload.expected_quote_version_id:
                        raise QuoteConcurrencyError(
                            "Quote version mismatch; quote was updated concurrently. Please review the latest price."
                        )

                    if quote.operator_selling_total_vnd is None:
                        raise BookingRequestValidationError(
                            "Offered quote is missing operator_selling_total_vnd.",
                            code="QUOTE_UNPRICED",
                        )

                    # Validate breakdown integrity before freezing immutable copy
                    immutable_breakdown_dict = copy.deepcopy(quote.quote_breakdown_json)
                    validated_breakdown = QuoteBreakdownSchema.model_validate(
                        immutable_breakdown_dict
                    )
                    if (
                        validated_breakdown.calculated_selling_total
                        != quote.operator_selling_total_vnd
                    ):
                        raise BookingRequestValidationError(
                            "Quote breakdown selling total does not match operator_selling_total_vnd.",
                            code="QUOTE_BREAKDOWN_MISMATCH",
                        )
                    if (
                        validated_breakdown.calculated_original_total
                        != quote.cgv_original_total_vnd
                    ):
                        raise BookingRequestValidationError(
                            "Quote breakdown original total does not match cgv_original_total_vnd.",
                            code="QUOTE_BREAKDOWN_MISMATCH",
                        )

                    agreed_orig_total = int(quote.cgv_original_total_vnd)
                    agreed_sell_total = int(quote.operator_selling_total_vnd)
                    if agreed_sell_total < agreed_orig_total:
                        agreed_comp = "CHEAPER"
                    elif agreed_sell_total == agreed_orig_total:
                        agreed_comp = "EQUAL"
                    else:
                        agreed_comp = "MORE_EXPENSIVE"

                    # 5. Transition quote atomically from OFFERED -> ACCEPTED
                    quote.quote_status = "ACCEPTED"
                    quote.updated_at = current_time
                    quote_audit_entry = {
                        "version_id": quote.version_id,
                        "timestamp": current_time.isoformat(),
                        "action": "ACCEPTED_VIA_BOOKING_REQUEST",
                        "principal": "CUSTOMER_CAPABILITY",
                    }
                    quote.audit_trail_json = list(quote.audit_trail_json or []) + [
                        quote_audit_entry
                    ]

                    # 6. Generate customer access secret and hash before persistence
                    request_id = uuid4()
                    raw_access_secret = self.generate_customer_access_secret()
                    access_secret_hash = hash_token(raw_access_secret)
                    request_secret_hash = hash_token(
                        generate_secure_token(prefix="cst_req_", nbytes=32)
                    )

                    claim_deadline = current_time + timedelta(
                        minutes=self._settings.CLAIM_SLA_MINUTES
                    )

                    initial_audit = self._audit.append_event(
                        [],
                        booking_request_id=request_id,
                        version_id=1,
                        old_state=None,
                        new_state=BookingRequestStatus.PENDING_REVIEW.value,
                        action="REQUEST_CREATED",
                        actor_type="CUSTOMER",
                        timestamp=current_time,
                        customer_notes=payload.customer_notes,
                        evidence={
                            "booking_quote_id": str(quote.id),
                            "quote_version_id": quote.version_id,
                            "agreed_cgv_original_total_vnd": agreed_orig_total,
                            "agreed_operator_selling_total_vnd": agreed_sell_total,
                        },
                    )

                    created_record = await self._request_repo.create_request(
                        session,
                        request_id=request_id,
                        booking_quote_id=quote.id,
                        source_snapshot_id=quote.source_snapshot_id,
                        request_status=BookingRequestStatus.PENDING_REVIEW.value,
                        customer_name=payload.customer_name,
                        customer_phone=payload.customer_phone,
                        customer_email=payload.customer_email,
                        customer_notes=payload.customer_notes,
                        customer_request_secret_hash=request_secret_hash,
                        customer_access_secret_hash=access_secret_hash,
                        agreed_cgv_original_total_vnd=agreed_orig_total,
                        agreed_operator_selling_total_vnd=agreed_sell_total,
                        agreed_comparison_status=agreed_comp,
                        agreed_breakdown_json=validated_breakdown.model_dump(
                            mode="json"
                        ),
                        audit_trail_json=initial_audit,
                        claim_deadline_at=claim_deadline,
                        created_at=current_time,
                    )

                    loaded_record = await self._request_repo.get_by_id(
                        session, created_record.id
                    )
                    assert loaded_record is not None

                    base_dto = build_customer_dto(loaded_record)
                    result_dto = CustomerBookingRequestCreatedDTO(
                        **base_dto.model_dump(),
                        customer_access_secret=raw_access_secret,
                    )

                    # 7. Persist encrypted idempotency replay record within the same atomic transaction
                    await self._idempotency.persist_encrypted_response(
                        session,
                        request_fingerprint=lookup.request_fingerprint,
                        idempotency_key=clean_idemp_key,
                        endpoint=endpoint,
                        booking_quote_id=quote.id,
                        booking_request_id=loaded_record.id,
                        response_status_code=201,
                        response_payload_dict=result_dto.model_dump(mode="json"),
                        now=current_time,
                    )

        if expired_error is not None:
            raise expired_error

        assert result_dto is not None
        return result_dto, is_replay_flag

    async def get_request_for_customer(
        self,
        session: AsyncSession,
        *,
        request_id: UUID,
        raw_access_token: str | None,
    ) -> CustomerBookingRequestDTO:
        """Retrieve customer-facing request status using X-Booking-Request-Token."""
        if not raw_access_token or not raw_access_token.strip():
            raise BookingRequestAccessDeniedError(
                "X-Booking-Request-Token header is required."
            )
        record = await self._request_repo.get_by_id(session, request_id)
        if record is None:
            raise BookingRequestNotFoundError(f"Booking request {request_id} not found.")

        if not verify_token_hash(raw_access_token.strip(), record.customer_access_secret_hash):
            raise BookingRequestAccessDeniedError(
                "Invalid customer access token for this booking request."
            )

        return build_customer_dto(record)

    async def get_request_by_quote_for_customer(
        self,
        session: AsyncSession,
        *,
        quote_id: UUID,
        raw_quote_token: str | None,
    ) -> CustomerBookingRequestDTO:
        """Recover customer-facing request status using parent quote's X-Quote-Token."""
        if not raw_quote_token or not raw_quote_token.strip():
            raise QuoteAccessDeniedError("X-Quote-Token header is required.")

        quote = await self._quote_repo.get_by_id(session, quote_id)
        if quote is None:
            raise QuoteNotFoundError(f"Booking quote {quote_id} not found.")

        if not verify_token_hash(raw_quote_token.strip(), quote.customer_token_hash):
            raise QuoteAccessDeniedError("Invalid X-Quote-Token for this quote.")

        record = await self._request_repo.get_by_quote_id(session, quote_id)
        if record is None:
            raise BookingRequestNotFoundError(
                f"No booking request exists for quote {quote_id}."
            )

        return build_customer_dto(record)

    async def cancel_request_for_customer(
        self,
        session: AsyncSession,
        *,
        request_id: UUID,
        raw_access_token: str | None,
        expected_version_id: int,
        customer_notes: str | None = None,
        now: datetime | None = None,
    ) -> CustomerBookingRequestDTO:
        """Cancel a BookingRequest on behalf of the customer when permitted by state machine."""
        if not raw_access_token or not raw_access_token.strip():
            raise BookingRequestAccessDeniedError(
                "X-Booking-Request-Token header is required."
            )
        clean_token = raw_access_token.strip()
        current_time = now or datetime.now(timezone.utc)

        async with _atomic_transaction(session):
            record = await self._request_repo.get_by_id_for_update(session, request_id)
            if record is None:
                raise BookingRequestNotFoundError(f"Booking request {request_id} not found.")

            if not verify_token_hash(clean_token, record.customer_access_secret_hash):
                raise BookingRequestAccessDeniedError(
                    "Invalid customer access token for this booking request."
                )

            self._state_machine.validate_customer_cancellation(
                record, expected_version_id=expected_version_id
            )

            old_state = record.request_status
            new_state = BookingRequestStatus.CANCELLED_CUSTOMER.value
            reason_code = BookingRequestReasonCode.CUSTOMER_WITHDRAWAL.value

            record.version_id += 1
            record.request_status = new_state
            record.cancellation_reason_code = reason_code
            record.cancellation_reason = customer_notes or "Customer voluntary withdrawal"
            if customer_notes:
                record.customer_notes = customer_notes
            record.closed_at = current_time
            record.updated_at = current_time
            record.audit_trail_json = self._audit.append_event(
                record.audit_trail_json,
                booking_request_id=record.id,
                version_id=record.version_id,
                old_state=old_state,
                new_state=new_state,
                action="CANCELLED_CUSTOMER",
                actor_type="CUSTOMER",
                timestamp=current_time,
                reason_code=reason_code,
                customer_notes=customer_notes,
            )

            await session.flush()
            return build_customer_dto(record)
