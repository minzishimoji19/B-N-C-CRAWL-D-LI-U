"""Centralized state machine, guard validation, and SLA computation for Booking Requests."""

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import re
from typing import Any

from app.core.config import Settings
from app.db.models.booking_request import BookingRequestRecord
from app.schemas.booking_request import (
    CUSTOMER_CANCELLABLE_STATES,
    TERMINAL_BOOKING_REQUEST_STATUS_STRINGS,
    AdminBookingRequestStatusUpdateRequest,
    BookingRequestAction,
    BookingRequestReasonCode,
    BookingRequestStatus,
    SLAStatusDTO,
    contains_sensitive_card_data,
)
from app.services.booking_requests.exceptions import (
    BookingRequestAccessDeniedError,
    BookingRequestConcurrencyError,
    BookingRequestValidationError,
    InvalidStateTransitionError,
    MissingOperatorIdError,
    PaymentAlreadyConfirmedError,
    PaymentNotYetConfirmedError,
    TerminalStateLockedError,
    UnrecognizedOperatorError,
)

_OPERATOR_ID_RE = re.compile(r"^[a-zA-Z0-9_-]{3,64}$")

_OPERATOR_CANCEL_REASON_CODES = frozenset(
    {
        BookingRequestReasonCode.CUSTOMER_UNREACHABLE.value,
        BookingRequestReasonCode.PAYMENT_UNVERIFIED.value,
        BookingRequestReasonCode.OPERATOR_SLA_TIMEOUT.value,
    }
)


@dataclass(frozen=True)
class ValidatedOperatorTransition:
    """Validated result of evaluating an operator transition against state machine rules."""

    resolved_action: BookingRequestAction
    audit_action_name: str
    old_state: str
    new_state: str
    reason_code: str | None
    operator_internal_notes: str | None
    operator_public_notes: str | None
    payment_evidence_ref: str | None
    fulfillment_evidence: dict[str, Any] | None


class BookingRequestStateMachineService:
    """Enforces canonical Sprint 3.1 state transitions, guards, operator roles, and SLAs."""

    def validate_operator_identity(self, operator_id: str | None, settings: Settings) -> str:
        """Validate X-Operator-Id format and membership in APPROVED_OPERATOR_IDS."""
        if operator_id is None:
            raise MissingOperatorIdError("X-Operator-Id header is required.")
        cleaned = operator_id.strip()
        if not cleaned or not _OPERATOR_ID_RE.match(cleaned):
            raise MissingOperatorIdError(
                "X-Operator-Id must match ^[a-zA-Z0-9_-]{3,64}$."
            )
        if cleaned not in settings.approved_operator_ids_list:
            raise UnrecognizedOperatorError(
                f"Operator '{cleaned}' is not in APPROVED_OPERATOR_IDS."
            )
        return cleaned

    def validate_customer_cancellation(
        self,
        record: BookingRequestRecord,
        *,
        expected_version_id: int,
    ) -> None:
        """Validate customer cancellation permissions, payment lock, and optimistic version."""
        if record.request_status in TERMINAL_BOOKING_REQUEST_STATUS_STRINGS:
            raise TerminalStateLockedError(
                f"Cannot cancel booking request in terminal state '{record.request_status}'."
            )

        if record.payment_confirmed_at is not None:
            raise PaymentAlreadyConfirmedError(
                "Payment has already been confirmed. Customer cancellation is no longer permitted."
            )

        cancellable_values = {s.value for s in CUSTOMER_CANCELLABLE_STATES}
        if record.request_status not in cancellable_values:
            raise InvalidStateTransitionError(
                f"Customer cancellation is not permitted while request is in state '{record.request_status}'.",
                code="CANCELLATION_NOT_PERMITTED_IN_STATE",
            )

        if record.version_id != expected_version_id:
            raise BookingRequestConcurrencyError(
                "Booking request was modified concurrently. Please refresh before cancelling."
            )

    def _resolve_action(
        self,
        current_status: str,
        payload: AdminBookingRequestStatusUpdateRequest,
    ) -> BookingRequestAction:
        """Deterministically resolve the intended operator action from action and/or new_status."""
        raw_action = payload.action.strip().upper() if payload.action else None
        target_status = payload.new_status.value if payload.new_status else None

        action_aliases = {
            "CLAIM": BookingRequestAction.CLAIM,
            "CLAIM_REQUEST": BookingRequestAction.CLAIM,
            "START_VERIFICATION": BookingRequestAction.START_VERIFICATION,
            "CONFIRM_AVAILABILITY": BookingRequestAction.CONFIRM_AVAILABILITY,
            "REJECT_UNAVAILABLE": BookingRequestAction.REJECT_UNAVAILABLE,
            "REJECT_PRICE_CHANGED": BookingRequestAction.REJECT_PRICE_CHANGED,
            "REQUEST_PAYMENT": BookingRequestAction.REQUEST_PAYMENT,
            "CONFIRM_PAYMENT": BookingRequestAction.CONFIRM_PAYMENT,
            "COMPLETE_FULFILLMENT": BookingRequestAction.COMPLETE_FULFILLMENT,
            "FULFILL": BookingRequestAction.COMPLETE_FULFILLMENT,
            "CANCEL_OPERATOR": BookingRequestAction.CANCEL_OPERATOR,
            "OPERATOR_CANCEL": BookingRequestAction.CANCEL_OPERATOR,
        }

        if raw_action is not None:
            if raw_action not in action_aliases:
                raise BookingRequestValidationError(
                    f"Unsupported operator action '{payload.action}'.",
                    code="INVALID_OPERATOR_ACTION",
                )
            resolved = action_aliases[raw_action]
            # Verify target_status consistency if both action and new_status were supplied
            expected_target_map = {
                BookingRequestAction.CLAIM: BookingRequestStatus.UNDER_VERIFICATION.value,
                BookingRequestAction.START_VERIFICATION: BookingRequestStatus.UNDER_VERIFICATION.value,
                BookingRequestAction.CONFIRM_AVAILABILITY: BookingRequestStatus.AVAILABILITY_CONFIRMED.value,
                BookingRequestAction.REJECT_UNAVAILABLE: BookingRequestStatus.REJECTED_UNAVAILABLE.value,
                BookingRequestAction.REJECT_PRICE_CHANGED: BookingRequestStatus.REJECTED_PRICE_CHANGED.value,
                BookingRequestAction.REQUEST_PAYMENT: BookingRequestStatus.AWAITING_CUSTOMER_PAYMENT.value,
                BookingRequestAction.CONFIRM_PAYMENT: BookingRequestStatus.AWAITING_CUSTOMER_PAYMENT.value,
                BookingRequestAction.COMPLETE_FULFILLMENT: BookingRequestStatus.FULFILLED.value,
                BookingRequestAction.CANCEL_OPERATOR: BookingRequestStatus.CANCELLED_OPERATOR.value,
            }
            if target_status is not None and target_status != expected_target_map[resolved]:
                raise BookingRequestValidationError(
                    f"Action '{resolved.value}' conflicts with new_status '{target_status}'.",
                    code="CONFLICTING_ACTION_AND_STATUS",
                )
            return resolved

        if target_status is None:
            raise BookingRequestValidationError(
                "Either 'action' or 'new_status' must be specified.",
                code="MISSING_ACTION_OR_STATUS",
            )

        status_to_action = {
            BookingRequestStatus.UNDER_VERIFICATION.value: BookingRequestAction.CLAIM,
            BookingRequestStatus.AVAILABILITY_CONFIRMED.value: BookingRequestAction.CONFIRM_AVAILABILITY,
            BookingRequestStatus.AWAITING_CUSTOMER_PAYMENT.value: BookingRequestAction.REQUEST_PAYMENT,
            BookingRequestStatus.FULFILLED.value: BookingRequestAction.COMPLETE_FULFILLMENT,
            BookingRequestStatus.REJECTED_UNAVAILABLE.value: BookingRequestAction.REJECT_UNAVAILABLE,
            BookingRequestStatus.REJECTED_PRICE_CHANGED.value: BookingRequestAction.REJECT_PRICE_CHANGED,
            BookingRequestStatus.CANCELLED_OPERATOR.value: BookingRequestAction.CANCEL_OPERATOR,
        }
        if target_status not in status_to_action:
            raise InvalidStateTransitionError(
                f"Operators cannot directly transition a booking request to '{target_status}'."
            )
        # Disambiguate AWAITING_CUSTOMER_PAYMENT -> AWAITING_CUSTOMER_PAYMENT without explicit action
        if (
            current_status == BookingRequestStatus.AWAITING_CUSTOMER_PAYMENT.value
            and target_status == BookingRequestStatus.AWAITING_CUSTOMER_PAYMENT.value
        ):
            raise BookingRequestValidationError(
                "Explicit action 'CONFIRM_PAYMENT' is required when request is already in AWAITING_CUSTOMER_PAYMENT.",
                code="MISSING_OPERATOR_ACTION",
            )
        return status_to_action[target_status]

    @staticmethod
    def _clean_text(val: str | None, field_name: str) -> str | None:
        if val is None:
            return None
        cleaned = val.strip()
        if not cleaned:
            return None
        if contains_sensitive_card_data(cleaned):
            raise BookingRequestValidationError(
                f"Sensitive payment card numbers or CVV codes are strictly prohibited in '{field_name}'.",
                code="SENSITIVE_PAYMENT_DATA_REJECTED",
            )
        return cleaned

    @staticmethod
    def _ensure_utc(dt: datetime) -> datetime:
        if dt.tzinfo is None:
            return dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)

    def validate_operator_transition(
        self,
        record: BookingRequestRecord,
        *,
        operator_id: str,
        payload: AdminBookingRequestStatusUpdateRequest,
        settings: Settings,
        now: datetime,
    ) -> ValidatedOperatorTransition:
        """Validate an operator state transition or sub-state action against all invariants."""
        current_status = record.request_status

        # 1. Terminal guard first
        if current_status in TERMINAL_BOOKING_REQUEST_STATUS_STRINGS:
            raise TerminalStateLockedError(
                f"Booking request is in terminal state '{current_status}' and is permanently locked."
            )

        # 2. Optimistic concurrency check
        if record.version_id != payload.expected_version_id:
            raise BookingRequestConcurrencyError(
                f"Expected version_id {payload.expected_version_id}, but current version_id is {record.version_id}."
            )

        # 3. Sanitize and check notes/refs for forbidden card/CVV data
        internal_notes = self._clean_text(payload.operator_internal_notes, "operator_internal_notes")
        public_notes = self._clean_text(payload.operator_public_notes, "operator_public_notes")
        payment_ref = self._clean_text(payload.payment_evidence_ref, "payment_evidence_ref")
        delivery_ref = self._clean_text(payload.delivery_evidence_ref, "delivery_evidence_ref")
        reason_code = payload.cancellation_reason_code.value if payload.cancellation_reason_code else None

        action = self._resolve_action(current_status, payload)

        # ---------------------------------------------------------------------
        # Action 1: CLAIM (PENDING_REVIEW -> UNDER_VERIFICATION)
        # ---------------------------------------------------------------------
        if action == BookingRequestAction.CLAIM:
            if current_status != BookingRequestStatus.PENDING_REVIEW.value:
                raise InvalidStateTransitionError(
                    f"Cannot claim booking request from state '{current_status}'."
                )
            if record.assigned_operator_id is not None:
                raise InvalidStateTransitionError(
                    "Booking request has already been claimed by an operator.",
                    code="REQUEST_ALREADY_CLAIMED",
                )
            return ValidatedOperatorTransition(
                resolved_action=action,
                audit_action_name="CLAIMED_FOR_VERIFICATION",
                old_state=current_status,
                new_state=BookingRequestStatus.UNDER_VERIFICATION.value,
                reason_code=None,
                operator_internal_notes=internal_notes,
                operator_public_notes=public_notes,
                payment_evidence_ref=None,
                fulfillment_evidence=None,
            )

        # ---------------------------------------------------------------------
        # Action 2: START_VERIFICATION (PENDING_REVIEW -> UNDER_VERIFICATION or within UNDER_VERIFICATION)
        # ---------------------------------------------------------------------
        if action == BookingRequestAction.START_VERIFICATION:
            if current_status == BookingRequestStatus.PENDING_REVIEW.value:
                return ValidatedOperatorTransition(
                    resolved_action=action,
                    audit_action_name="VERIFICATION_STARTED",
                    old_state=current_status,
                    new_state=BookingRequestStatus.UNDER_VERIFICATION.value,
                    reason_code=None,
                    operator_internal_notes=internal_notes,
                    operator_public_notes=public_notes,
                    payment_evidence_ref=None,
                    fulfillment_evidence=None,
                )
            if current_status == BookingRequestStatus.UNDER_VERIFICATION.value:
                if record.assigned_operator_id and record.assigned_operator_id != operator_id:
                    raise BookingRequestAccessDeniedError(
                        f"Request is assigned to operator '{record.assigned_operator_id}', not '{operator_id}'.",
                        code="OPERATOR_NOT_ASSIGNED",
                    )
                return ValidatedOperatorTransition(
                    resolved_action=action,
                    audit_action_name="VERIFICATION_STARTED",
                    old_state=current_status,
                    new_state=BookingRequestStatus.UNDER_VERIFICATION.value,
                    reason_code=None,
                    operator_internal_notes=internal_notes,
                    operator_public_notes=public_notes,
                    payment_evidence_ref=None,
                    fulfillment_evidence=None,
                )
            raise InvalidStateTransitionError(
                f"Cannot start verification from state '{current_status}'."
            )

        # ---------------------------------------------------------------------
        # Action 3: CONFIRM_AVAILABILITY (UNDER_VERIFICATION -> AVAILABILITY_CONFIRMED)
        # ---------------------------------------------------------------------
        if action == BookingRequestAction.CONFIRM_AVAILABILITY:
            if current_status != BookingRequestStatus.UNDER_VERIFICATION.value:
                raise InvalidStateTransitionError(
                    f"Cannot confirm availability from state '{current_status}'. Request must be UNDER_VERIFICATION."
                )
            if record.assigned_operator_id != operator_id:
                raise BookingRequestAccessDeniedError(
                    f"Only the assigned operator ('{record.assigned_operator_id}') can confirm availability.",
                    code="OPERATOR_NOT_ASSIGNED",
                )
            if not internal_notes:
                raise BookingRequestValidationError(
                    "operator_internal_notes detailing manual CGV seat check is mandatory when confirming availability.",
                    code="MISSING_VERIFICATION_NOTES",
                )
            return ValidatedOperatorTransition(
                resolved_action=action,
                audit_action_name="AVAILABILITY_CONFIRMED",
                old_state=current_status,
                new_state=BookingRequestStatus.AVAILABILITY_CONFIRMED.value,
                reason_code=None,
                operator_internal_notes=internal_notes,
                operator_public_notes=public_notes,
                payment_evidence_ref=None,
                fulfillment_evidence=None,
            )

        # ---------------------------------------------------------------------
        # Action 4: REQUEST_PAYMENT (AVAILABILITY_CONFIRMED -> AWAITING_CUSTOMER_PAYMENT)
        # ---------------------------------------------------------------------
        if action == BookingRequestAction.REQUEST_PAYMENT:
            if current_status != BookingRequestStatus.AVAILABILITY_CONFIRMED.value:
                raise InvalidStateTransitionError(
                    f"Cannot request customer payment from state '{current_status}'. Availability must be confirmed first."
                )
            if record.assigned_operator_id and record.assigned_operator_id != operator_id:
                raise BookingRequestAccessDeniedError(
                    f"Only the assigned operator ('{record.assigned_operator_id}') can request payment.",
                    code="OPERATOR_NOT_ASSIGNED",
                )
            effective_public = public_notes or record.operator_public_notes
            if not effective_public:
                raise BookingRequestValidationError(
                    "operator_public_notes with customer payment instructions is mandatory when requesting payment.",
                    code="MISSING_PAYMENT_INSTRUCTIONS",
                )
            return ValidatedOperatorTransition(
                resolved_action=action,
                audit_action_name="PAYMENT_REQUESTED",
                old_state=current_status,
                new_state=BookingRequestStatus.AWAITING_CUSTOMER_PAYMENT.value,
                reason_code=None,
                operator_internal_notes=internal_notes,
                operator_public_notes=public_notes,
                payment_evidence_ref=None,
                fulfillment_evidence=None,
            )

        # ---------------------------------------------------------------------
        # Action 5: CONFIRM_PAYMENT (within AWAITING_CUSTOMER_PAYMENT)
        # ---------------------------------------------------------------------
        if action == BookingRequestAction.CONFIRM_PAYMENT:
            if current_status != BookingRequestStatus.AWAITING_CUSTOMER_PAYMENT.value:
                raise InvalidStateTransitionError(
                    f"CONFIRM_PAYMENT is only allowed in AWAITING_CUSTOMER_PAYMENT, not '{current_status}'."
                )
            if record.payment_confirmed_at is not None:
                raise PaymentAlreadyConfirmedError(
                    "Customer payment has already been confirmed."
                )
            evidence: dict[str, Any] = {"confirmed_by_operator_id": operator_id}
            if payment_ref:
                evidence["payment_evidence_ref"] = payment_ref
            return ValidatedOperatorTransition(
                resolved_action=action,
                audit_action_name="PAYMENT_CONFIRMED",
                old_state=current_status,
                new_state=BookingRequestStatus.AWAITING_CUSTOMER_PAYMENT.value,
                reason_code=None,
                operator_internal_notes=internal_notes,
                operator_public_notes=public_notes,
                payment_evidence_ref=payment_ref,
                fulfillment_evidence=evidence,
            )

        # ---------------------------------------------------------------------
        # Action 6: COMPLETE_FULFILLMENT (AWAITING_CUSTOMER_PAYMENT -> FULFILLED)
        # ---------------------------------------------------------------------
        if action == BookingRequestAction.COMPLETE_FULFILLMENT:
            if current_status != BookingRequestStatus.AWAITING_CUSTOMER_PAYMENT.value:
                raise InvalidStateTransitionError(
                    f"Cannot fulfill booking request from state '{current_status}'. Must be AWAITING_CUSTOMER_PAYMENT."
                )
            if record.payment_confirmed_at is None:
                raise PaymentNotYetConfirmedError(
                    "Customer payment must be confirmed via CONFIRM_PAYMENT before completing fulfillment."
                )

            raw_booking_ref = (payload.cgv_booking_ref or "").strip()
            raw_fulf_op = (payload.fulfilling_operator_id or "").strip()

            missing_fields: list[str] = []
            if len(raw_booking_ref) < 5:
                missing_fields.append("cgv_booking_ref (min 5 chars)")
            if not raw_fulf_op:
                missing_fields.append("fulfilling_operator_id")
            if payload.cgv_purchase_at is None:
                missing_fields.append("cgv_purchase_at")
            if payload.ticket_delivery_at is None:
                missing_fields.append("ticket_delivery_at")
            if payload.ticket_delivery_method is None:
                missing_fields.append("ticket_delivery_method")

            if missing_fields:
                raise BookingRequestValidationError(
                    f"Missing or invalid mandatory fulfillment evidence: {', '.join(missing_fields)}.",
                    code="MISSING_FULFILLMENT_EVIDENCE",
                )

            if contains_sensitive_card_data(raw_booking_ref):
                raise BookingRequestValidationError(
                    "cgv_booking_ref must not contain payment card numbers.",
                    code="SENSITIVE_PAYMENT_DATA_REJECTED",
                )

            # Validate fulfilling_operator_id against whitelist AND authenticated X-Operator-Id
            if raw_fulf_op not in settings.approved_operator_ids_list:
                raise UnrecognizedOperatorError(
                    f"fulfilling_operator_id '{raw_fulf_op}' is not in APPROVED_OPERATOR_IDS."
                )
            if raw_fulf_op != operator_id:
                raise BookingRequestAccessDeniedError(
                    f"fulfilling_operator_id ('{raw_fulf_op}') must match authenticated X-Operator-Id ('{operator_id}').",
                    code="OPERATOR_ATTRIBUTION_MISMATCH",
                )

            purchase_dt = self._ensure_utc(payload.cgv_purchase_at)  # type: ignore[arg-type]
            delivery_dt = self._ensure_utc(payload.ticket_delivery_at)  # type: ignore[arg-type]
            skew_allowance = timedelta(seconds=60)
            if purchase_dt > now + skew_allowance:
                raise BookingRequestValidationError(
                    "cgv_purchase_at cannot be in the future.",
                    code="INVALID_FULFILLMENT_TIMESTAMPS",
                )
            if delivery_dt > now + skew_allowance:
                raise BookingRequestValidationError(
                    "ticket_delivery_at cannot be in the future.",
                    code="INVALID_FULFILLMENT_TIMESTAMPS",
                )
            if delivery_dt < purchase_dt:
                raise BookingRequestValidationError(
                    "ticket_delivery_at cannot precede cgv_purchase_at.",
                    code="INVALID_FULFILLMENT_TIMESTAMPS",
                )

            recipient = self._clean_text(
                payload.ticket_delivery_recipient, "ticket_delivery_recipient"
            )
            fulf_evidence: dict[str, Any] = {
                "cgv_booking_ref": raw_booking_ref,
                "cgv_purchase_at": purchase_dt.isoformat(),
                "fulfilling_operator_id": raw_fulf_op,
                "ticket_delivery_method": payload.ticket_delivery_method.value,  # type: ignore[union-attr]
                "ticket_delivery_at": delivery_dt.isoformat(),
                "ticket_delivery_recipient": recipient,
                "delivery_evidence_ref": delivery_ref,
            }
            if payment_ref:
                fulf_evidence["payment_evidence_ref"] = payment_ref
            return ValidatedOperatorTransition(
                resolved_action=action,
                audit_action_name="FULFILLED",
                old_state=current_status,
                new_state=BookingRequestStatus.FULFILLED.value,
                reason_code=None,
                operator_internal_notes=internal_notes,
                operator_public_notes=public_notes,
                payment_evidence_ref=payment_ref,
                fulfillment_evidence={
                    **fulf_evidence,
                    "_parsed_purchase_at": purchase_dt,
                    "_parsed_delivery_at": delivery_dt,
                },
            )

        # ---------------------------------------------------------------------
        # Action 7: REJECT_UNAVAILABLE
        # ---------------------------------------------------------------------
        if action == BookingRequestAction.REJECT_UNAVAILABLE:
            allowed_from = {
                BookingRequestStatus.UNDER_VERIFICATION.value,
                BookingRequestStatus.AVAILABILITY_CONFIRMED.value,
                BookingRequestStatus.AWAITING_CUSTOMER_PAYMENT.value,
            }
            if current_status not in allowed_from:
                raise InvalidStateTransitionError(
                    f"Cannot reject as unavailable from state '{current_status}'. Operator must claim and verify first."
                )
            if not reason_code:
                raise BookingRequestValidationError(
                    "cancellation_reason_code 'SEATS_UNAVAILABLE_CGV' is required when rejecting unavailable seats.",
                    code="MISSING_REASON_CODE",
                )
            if reason_code != BookingRequestReasonCode.SEATS_UNAVAILABLE_CGV.value:
                raise BookingRequestValidationError(
                    f"REJECTED_UNAVAILABLE requires reason code 'SEATS_UNAVAILABLE_CGV', got '{reason_code}'.",
                    code="INVALID_REASON_CODE",
                )
            if not internal_notes or not public_notes:
                raise BookingRequestValidationError(
                    "Both operator_internal_notes and operator_public_notes are required when rejecting a request.",
                    code="MISSING_REJECTION_NOTES",
                )
            return ValidatedOperatorTransition(
                resolved_action=action,
                audit_action_name="REJECTED_UNAVAILABLE",
                old_state=current_status,
                new_state=BookingRequestStatus.REJECTED_UNAVAILABLE.value,
                reason_code=reason_code,
                operator_internal_notes=internal_notes,
                operator_public_notes=public_notes,
                payment_evidence_ref=None,
                fulfillment_evidence=None,
            )

        # ---------------------------------------------------------------------
        # Action 8: REJECT_PRICE_CHANGED
        # ---------------------------------------------------------------------
        if action == BookingRequestAction.REJECT_PRICE_CHANGED:
            allowed_from = {
                BookingRequestStatus.UNDER_VERIFICATION.value,
                BookingRequestStatus.AVAILABILITY_CONFIRMED.value,
                BookingRequestStatus.AWAITING_CUSTOMER_PAYMENT.value,
            }
            if current_status not in allowed_from:
                raise InvalidStateTransitionError(
                    f"Cannot reject for price discrepancy from state '{current_status}'. Operator must claim and verify first."
                )
            if not reason_code:
                raise BookingRequestValidationError(
                    "cancellation_reason_code 'CGV_PRICE_DISCREPANCY' is required when rejecting due to price change.",
                    code="MISSING_REASON_CODE",
                )
            if reason_code != BookingRequestReasonCode.CGV_PRICE_DISCREPANCY.value:
                raise BookingRequestValidationError(
                    f"REJECTED_PRICE_CHANGED requires reason code 'CGV_PRICE_DISCREPANCY', got '{reason_code}'.",
                    code="INVALID_REASON_CODE",
                )
            if not internal_notes or not public_notes:
                raise BookingRequestValidationError(
                    "Both operator_internal_notes and operator_public_notes are required when rejecting a request.",
                    code="MISSING_REJECTION_NOTES",
                )
            return ValidatedOperatorTransition(
                resolved_action=action,
                audit_action_name="REJECTED_PRICE_CHANGED",
                old_state=current_status,
                new_state=BookingRequestStatus.REJECTED_PRICE_CHANGED.value,
                reason_code=reason_code,
                operator_internal_notes=internal_notes,
                operator_public_notes=public_notes,
                payment_evidence_ref=None,
                fulfillment_evidence=None,
            )

        # ---------------------------------------------------------------------
        # Action 9: CANCEL_OPERATOR
        # ---------------------------------------------------------------------
        if action == BookingRequestAction.CANCEL_OPERATOR:
            allowed_from = {
                BookingRequestStatus.PENDING_REVIEW.value,
                BookingRequestStatus.UNDER_VERIFICATION.value,
                BookingRequestStatus.AVAILABILITY_CONFIRMED.value,
                BookingRequestStatus.AWAITING_CUSTOMER_PAYMENT.value,
            }
            if current_status not in allowed_from:
                raise InvalidStateTransitionError(
                    f"Cannot operator-cancel request from state '{current_status}'."
                )
            if not reason_code:
                raise BookingRequestValidationError(
                    "cancellation_reason_code is required when operator cancels a booking request.",
                    code="MISSING_REASON_CODE",
                )
            if reason_code not in _OPERATOR_CANCEL_REASON_CODES:
                raise BookingRequestValidationError(
                    f"Invalid operator cancellation reason code '{reason_code}'. "
                    f"Allowed: {', '.join(sorted(_OPERATOR_CANCEL_REASON_CODES))}.",
                    code="INVALID_REASON_CODE",
                )
            if reason_code == BookingRequestReasonCode.PAYMENT_UNVERIFIED.value:
                if current_status != BookingRequestStatus.AWAITING_CUSTOMER_PAYMENT.value:
                    raise InvalidStateTransitionError(
                        "Reason code 'PAYMENT_UNVERIFIED' is only permitted in AWAITING_CUSTOMER_PAYMENT state."
                    )
                if record.payment_confirmed_at is not None:
                    raise PaymentAlreadyConfirmedError(
                        "Cannot cancel with PAYMENT_UNVERIFIED after payment has already been confirmed."
                    )
            if not internal_notes or not public_notes:
                raise BookingRequestValidationError(
                    "Both operator_internal_notes and operator_public_notes are required when cancelling a request.",
                    code="MISSING_CANCELLATION_NOTES",
                )
            return ValidatedOperatorTransition(
                resolved_action=action,
                audit_action_name="CANCELLED_OPERATOR",
                old_state=current_status,
                new_state=BookingRequestStatus.CANCELLED_OPERATOR.value,
                reason_code=reason_code,
                operator_internal_notes=internal_notes,
                operator_public_notes=public_notes,
                payment_evidence_ref=None,
                fulfillment_evidence=None,
            )

        raise InvalidStateTransitionError(f"Unsupported transition action '{action}'.")

    def compute_sla_status(
        self,
        record: BookingRequestRecord,
        *,
        settings: Settings,
        now: datetime | None = None,
    ) -> SLAStatusDTO:
        """Compute multi-stage SLA deadlines and dynamic overdue indicators."""
        current_time = now or datetime.now(timezone.utc)

        claim_deadline = record.claim_deadline_at or (
            record.created_at + timedelta(minutes=settings.CLAIM_SLA_MINUTES)
        )
        verif_deadline = record.verification_deadline_at or (
            (record.claimed_at + timedelta(minutes=settings.VERIFICATION_SLA_MINUTES))
            if record.claimed_at is not None
            else None
        )
        pay_deadline = record.payment_deadline_at or (
            (record.payment_requested_at + timedelta(minutes=settings.PAYMENT_SLA_MINUTES))
            if record.payment_requested_at is not None
            else None
        )
        fulf_deadline = record.fulfillment_deadline_at or (
            (record.payment_confirmed_at + timedelta(minutes=settings.FULFILLMENT_SLA_MINUTES))
            if record.payment_confirmed_at is not None
            else None
        )

        is_claim_overdue = bool(
            record.request_status == BookingRequestStatus.PENDING_REVIEW.value
            and claim_deadline is not None
            and current_time > claim_deadline
        )
        is_verif_overdue = bool(
            record.request_status == BookingRequestStatus.UNDER_VERIFICATION.value
            and verif_deadline is not None
            and current_time > verif_deadline
        )
        is_pay_overdue = bool(
            record.request_status == BookingRequestStatus.AWAITING_CUSTOMER_PAYMENT.value
            and record.payment_confirmed_at is None
            and pay_deadline is not None
            and current_time > pay_deadline
        )
        is_fulf_overdue = bool(
            record.request_status == BookingRequestStatus.AWAITING_CUSTOMER_PAYMENT.value
            and record.payment_confirmed_at is not None
            and fulf_deadline is not None
            and current_time > fulf_deadline
        )

        return SLAStatusDTO(
            claim_deadline_at=claim_deadline,
            verification_deadline_at=verif_deadline,
            payment_deadline_at=pay_deadline,
            fulfillment_deadline_at=fulf_deadline,
            is_claim_overdue=is_claim_overdue,
            is_verification_overdue=is_verif_overdue,
            is_payment_overdue=is_pay_overdue,
            is_fulfillment_overdue=is_fulf_overdue,
            is_overdue=any(
                (is_claim_overdue, is_verif_overdue, is_pay_overdue, is_fulf_overdue)
            ),
        )
