"""Operator-side administrative business logic for managing Booking Requests."""

from datetime import datetime, timedelta, timezone
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.db.models.booking_request import BookingRequestRecord
from app.schemas.booking_request import (
    AdminBookingRequestDetailDTO,
    AdminBookingRequestStatusUpdateRequest,
    AdminBookingRequestSummaryDTO,
    BookingRequestAction,
    BookingRequestReasonCode,
    BookingRequestStatus,
    CustomerContactDTO,
    mask_email,
    mask_phone_number,
)
from app.services.booking_requests.audit_service import BookingRequestAuditService
from app.services.booking_requests.exceptions import BookingRequestNotFoundError
from app.services.booking_requests.repository import BookingRequestRepository
from app.services.booking_requests.service import (
    _atomic_transaction,
    build_agreed_pricing_dto,
    build_snapshot_context_dto,
)
from app.services.booking_requests.state_machine import (
    BookingRequestStateMachineService,
)

_INTERNAL_NOTE_EXCERPT_LEN = 120


class BookingRequestOperatorService:
    """Implements operator listing, inspection, claiming, verification, payment, and fulfillment."""

    def __init__(
        self,
        *,
        settings: Settings | None = None,
        request_repo: BookingRequestRepository | None = None,
        state_machine: BookingRequestStateMachineService | None = None,
        audit_service: BookingRequestAuditService | None = None,
    ) -> None:
        self._settings = settings or get_settings()
        self._request_repo = request_repo or BookingRequestRepository()
        self._state_machine = state_machine or BookingRequestStateMachineService()
        self._audit = audit_service or BookingRequestAuditService()

    def build_summary_dto(
        self, record: BookingRequestRecord, *, now: datetime | None = None
    ) -> AdminBookingRequestSummaryDTO:
        """Transform BookingRequestRecord into PII-masked AdminBookingRequestSummaryDTO."""
        current_time = now or datetime.now(timezone.utc)
        sla = self._state_machine.compute_sla_status(
            record, settings=self._settings, now=current_time
        )
        diff_vnd = record.agreed_operator_selling_total_vnd - record.agreed_cgv_original_total_vnd
        if record.agreed_comparison_status in ("CHEAPER", "EQUAL", "MORE_EXPENSIVE"):
            comp_status = record.agreed_comparison_status
        elif diff_vnd < 0:
            comp_status = "CHEAPER"
        elif diff_vnd == 0:
            comp_status = "EQUAL"
        else:
            comp_status = "MORE_EXPENSIVE"

        raw_bd = record.agreed_breakdown_json or {}
        ord_seats = raw_bd.get("ordinary_seats", [])
        sb_pairs = raw_bd.get("sweetbox_pairs", [])
        component_count = len(ord_seats) + len(sb_pairs)
        total_seat_count = len(ord_seats) + (len(sb_pairs) * 2)

        excerpt: str | None = None
        if record.operator_internal_notes:
            note = record.operator_internal_notes.strip()
            excerpt = (
                f"{note[:_INTERNAL_NOTE_EXCERPT_LEN]}..."
                if len(note) > _INTERNAL_NOTE_EXCERPT_LEN
                else note
            )

        return AdminBookingRequestSummaryDTO(
            request_id=record.id,
            booking_quote_id=record.booking_quote_id,
            source_snapshot_id=record.source_snapshot_id,
            request_status=BookingRequestStatus(record.request_status),
            is_payment_confirmed=record.payment_confirmed_at is not None,
            customer_name=record.customer_name,
            customer_phone_masked=mask_phone_number(record.customer_phone),
            customer_email_masked=mask_email(record.customer_email),
            agreed_cgv_original_total_vnd=record.agreed_cgv_original_total_vnd,
            agreed_operator_selling_total_vnd=record.agreed_operator_selling_total_vnd,
            price_difference_vnd=diff_vnd,
            comparison_status=comp_status,  # type: ignore[arg-type]
            selected_component_count=component_count,
            total_seat_count=total_seat_count,
            assigned_operator_id=record.assigned_operator_id,
            fulfilling_operator_id=record.fulfilling_operator_id,
            operator_public_notes=record.operator_public_notes,
            operator_internal_notes_excerpt=excerpt,
            cancellation_reason_code=(
                BookingRequestReasonCode(record.cancellation_reason_code)
                if record.cancellation_reason_code
                else None
            ),
            sla_status=sla,
            snapshot_context=build_snapshot_context_dto(record),
            created_at=record.created_at,
            updated_at=record.updated_at,
            claimed_at=record.claimed_at,
            payment_requested_at=record.payment_requested_at,
            payment_confirmed_at=record.payment_confirmed_at,
            fulfilled_at=record.fulfilled_at,
            closed_at=record.closed_at,
            version_id=record.version_id,
        )

    def build_detail_dto(
        self, record: BookingRequestRecord, *, now: datetime | None = None
    ) -> AdminBookingRequestDetailDTO:
        """Transform BookingRequestRecord into complete AdminBookingRequestDetailDTO."""
        current_time = now or datetime.now(timezone.utc)
        sla = self._state_machine.compute_sla_status(
            record, settings=self._settings, now=current_time
        )
        return AdminBookingRequestDetailDTO(
            request_id=record.id,
            booking_quote_id=record.booking_quote_id,
            source_snapshot_id=record.source_snapshot_id,
            request_status=BookingRequestStatus(record.request_status),
            is_payment_confirmed=record.payment_confirmed_at is not None,
            customer_contact=CustomerContactDTO(
                customer_name=record.customer_name,
                customer_phone=record.customer_phone,
                customer_email=record.customer_email,
                customer_notes=record.customer_notes,
            ),
            agreed_pricing=build_agreed_pricing_dto(record),
            snapshot_context=build_snapshot_context_dto(record),
            assigned_operator_id=record.assigned_operator_id,
            fulfilling_operator_id=record.fulfilling_operator_id,
            operator_internal_notes=record.operator_internal_notes,
            operator_public_notes=record.operator_public_notes,
            cancellation_reason_code=(
                BookingRequestReasonCode(record.cancellation_reason_code)
                if record.cancellation_reason_code
                else None
            ),
            payment_evidence_ref=record.payment_evidence_ref,
            cgv_booking_ref=record.cgv_booking_ref,
            cgv_purchase_at=record.cgv_purchase_at,
            ticket_delivery_method=(
                record.ticket_delivery_method  # type: ignore[arg-type]
                if record.ticket_delivery_method
                else None
            ),
            ticket_delivery_recipient=record.ticket_delivery_recipient,
            ticket_delivery_at=record.ticket_delivery_at,
            delivery_evidence_ref=record.delivery_evidence_ref,
            sla_status=sla,
            created_at=record.created_at,
            updated_at=record.updated_at,
            claimed_at=record.claimed_at,
            verification_started_at=record.verification_started_at,
            verified_at=record.availability_confirmed_at,
            payment_requested_at=record.payment_requested_at,
            payment_confirmed_at=record.payment_confirmed_at,
            fulfilled_at=record.fulfilled_at,
            closed_at=record.closed_at,
            version_id=record.version_id,
            audit_trail=list(record.audit_trail_json or []),
        )

    async def list_requests(
        self,
        session: AsyncSession,
        *,
        page: int = 1,
        page_size: int = 20,
        status_filter: str | None = None,
        is_overdue: bool | None = None,
        search: str | None = None,
        sort_by: str = "created_at",
        sort_order: str = "desc",
        now: datetime | None = None,
    ) -> tuple[list[AdminBookingRequestSummaryDTO], int]:
        """List booking requests with masked PII, filters, search, and SLA evaluation."""
        current_time = now or datetime.now(timezone.utc)
        records, total_items = await self._request_repo.list_requests(
            session,
            settings=self._settings,
            page=page,
            page_size=page_size,
            status_filter=status_filter,
            is_overdue=is_overdue,
            search=search,
            sort_by=sort_by,
            sort_order=sort_order,
            now=current_time,
        )
        summaries = [self.build_summary_dto(rec, now=current_time) for rec in records]
        return summaries, total_items

    async def get_request_detail(
        self,
        session: AsyncSession,
        *,
        request_id: UUID,
        now: datetime | None = None,
    ) -> AdminBookingRequestDetailDTO:
        """Retrieve complete operator detail view for a single BookingRequest."""
        record = await self._request_repo.get_by_id(session, request_id)
        if record is None:
            raise BookingRequestNotFoundError(f"Booking request {request_id} not found.")
        return self.build_detail_dto(record, now=now)

    async def update_request_status(
        self,
        session: AsyncSession,
        *,
        request_id: UUID,
        raw_operator_id: str | None,
        payload: AdminBookingRequestStatusUpdateRequest,
        now: datetime | None = None,
    ) -> AdminBookingRequestDetailDTO:
        """Execute a validated, concurrency-safe operator transition or payment confirmation."""
        operator_id = self._state_machine.validate_operator_identity(
            raw_operator_id, self._settings
        )
        current_time = now or datetime.now(timezone.utc)

        async with _atomic_transaction(session):
            record = await self._request_repo.get_by_id_for_update(session, request_id)
            if record is None:
                raise BookingRequestNotFoundError(f"Booking request {request_id} not found.")

            validated = self._state_machine.validate_operator_transition(
                record,
                operator_id=operator_id,
                payload=payload,
                settings=self._settings,
                now=current_time,
            )

            # Note: Agreed pricing columns (agreed_cgv_original_total_vnd,
            # agreed_operator_selling_total_vnd, agreed_breakdown_json) are NEVER touched here.
            record.version_id += 1
            record.request_status = validated.new_state
            record.updated_at = current_time

            if validated.operator_internal_notes is not None:
                record.operator_internal_notes = validated.operator_internal_notes
            if validated.operator_public_notes is not None:
                record.operator_public_notes = validated.operator_public_notes

            action = validated.resolved_action
            audit_evidence: dict | None = None

            if action == BookingRequestAction.CLAIM:
                record.assigned_operator_id = operator_id
                record.claimed_at = current_time
                record.verification_started_at = current_time
                record.verification_deadline_at = current_time + timedelta(
                    minutes=self._settings.VERIFICATION_SLA_MINUTES
                )

            elif action == BookingRequestAction.START_VERIFICATION:
                if record.assigned_operator_id is None:
                    record.assigned_operator_id = operator_id
                if record.claimed_at is None:
                    record.claimed_at = current_time
                record.verification_started_at = current_time
                if record.verification_deadline_at is None:
                    record.verification_deadline_at = current_time + timedelta(
                        minutes=self._settings.VERIFICATION_SLA_MINUTES
                    )

            elif action == BookingRequestAction.CONFIRM_AVAILABILITY:
                record.availability_confirmed_at = current_time

            elif action == BookingRequestAction.REQUEST_PAYMENT:
                record.payment_requested_at = current_time
                record.payment_deadline_at = current_time + timedelta(
                    minutes=self._settings.PAYMENT_SLA_MINUTES
                )

            elif action == BookingRequestAction.CONFIRM_PAYMENT:
                record.payment_confirmed_at = current_time
                record.fulfillment_deadline_at = current_time + timedelta(
                    minutes=self._settings.FULFILLMENT_SLA_MINUTES
                )
                if validated.payment_evidence_ref is not None:
                    record.payment_evidence_ref = validated.payment_evidence_ref
                audit_evidence = dict(validated.fulfillment_evidence or {})

            elif action == BookingRequestAction.COMPLETE_FULFILLMENT:
                assert validated.fulfillment_evidence is not None
                ev = dict(validated.fulfillment_evidence)
                purchase_dt = ev.pop("_parsed_purchase_at")
                delivery_dt = ev.pop("_parsed_delivery_at")
                record.fulfilling_operator_id = ev["fulfilling_operator_id"]
                record.cgv_booking_ref = ev["cgv_booking_ref"]
                record.cgv_purchase_at = purchase_dt
                record.ticket_delivery_method = ev["ticket_delivery_method"]
                record.ticket_delivery_at = delivery_dt
                record.ticket_delivery_recipient = ev.get("ticket_delivery_recipient")
                record.delivery_evidence_ref = ev.get("delivery_evidence_ref")
                if validated.payment_evidence_ref is not None:
                    record.payment_evidence_ref = validated.payment_evidence_ref
                record.fulfilled_at = current_time
                record.closed_at = current_time
                audit_evidence = ev

            elif action in (
                BookingRequestAction.REJECT_UNAVAILABLE,
                BookingRequestAction.REJECT_PRICE_CHANGED,
            ):
                record.cancellation_reason_code = validated.reason_code
                record.rejection_code = validated.reason_code
                record.rejection_reason = validated.operator_public_notes
                record.closed_at = current_time

            elif action == BookingRequestAction.CANCEL_OPERATOR:
                record.cancellation_reason_code = validated.reason_code
                record.cancellation_reason = validated.operator_public_notes
                record.closed_at = current_time

            record.audit_trail_json = self._audit.append_event(
                record.audit_trail_json,
                booking_request_id=record.id,
                version_id=record.version_id,
                old_state=validated.old_state,
                new_state=validated.new_state,
                action=validated.audit_action_name,
                actor_type="OPERATOR",
                operator_id=operator_id,
                timestamp=current_time,
                reason_code=validated.reason_code,
                operator_internal_notes=validated.operator_internal_notes,
                operator_public_notes=validated.operator_public_notes,
                evidence=audit_evidence,
            )

            await session.flush()
            return self.build_detail_dto(record, now=current_time)
