"""Append-only structured audit trail service for BookingRequest lifecycle events."""

from datetime import datetime
from typing import Any, Literal
from uuid import UUID


class BookingRequestAuditService:
    """Constructs and appends sanitized, immutable audit entries to BookingRequest records.

    Security invariant:
    - Never accepts or stores raw customer access secrets, quote capability tokens, or API keys.
    """

    def build_entry(
        self,
        *,
        booking_request_id: UUID,
        version_id: int,
        old_state: str | None,
        new_state: str,
        action: str,
        actor_type: Literal["CUSTOMER", "OPERATOR"],
        timestamp: datetime,
        operator_id: str | None = None,
        reason_code: str | None = None,
        operator_internal_notes: str | None = None,
        operator_public_notes: str | None = None,
        customer_notes: str | None = None,
        evidence: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Build a canonical structured audit event dictionary."""
        entry: dict[str, Any] = {
            "booking_request_id": str(booking_request_id),
            "version_id": version_id,
            "old_state": old_state,
            "new_state": new_state,
            "action": action,
            "actor_type": actor_type,
            "operator_id": operator_id,
            "timestamp": timestamp.isoformat(),
            "reason_code": reason_code,
        }
        if operator_internal_notes is not None:
            entry["operator_internal_notes"] = operator_internal_notes
        if operator_public_notes is not None:
            entry["operator_public_notes"] = operator_public_notes
        if customer_notes is not None:
            entry["customer_notes"] = customer_notes
        if evidence:
            entry["evidence"] = dict(evidence)
        return entry

    def append_event(
        self,
        existing_trail: list[dict[str, Any]] | None,
        *,
        booking_request_id: UUID,
        version_id: int,
        old_state: str | None,
        new_state: str,
        action: str,
        actor_type: Literal["CUSTOMER", "OPERATOR"],
        timestamp: datetime,
        operator_id: str | None = None,
        reason_code: str | None = None,
        operator_internal_notes: str | None = None,
        operator_public_notes: str | None = None,
        customer_notes: str | None = None,
        evidence: dict[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        """Return a new list appending the structured audit entry (preserving JSONB change tracking)."""
        entry = self.build_entry(
            booking_request_id=booking_request_id,
            version_id=version_id,
            old_state=old_state,
            new_state=new_state,
            action=action,
            actor_type=actor_type,
            timestamp=timestamp,
            operator_id=operator_id,
            reason_code=reason_code,
            operator_internal_notes=operator_internal_notes,
            operator_public_notes=operator_public_notes,
            customer_notes=customer_notes,
            evidence=evidence,
        )
        return list(existing_trail or []) + [entry]
