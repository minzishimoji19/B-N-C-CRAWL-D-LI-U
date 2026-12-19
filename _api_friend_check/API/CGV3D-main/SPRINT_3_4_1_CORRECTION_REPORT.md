# SPRINT 3.4.1 — OPERATOR DASHBOARD CORRECTION REPORT

**Project:** CGV 3D Booking Assistance Platform  
**Sprint:** 3.4.1 — Corrective Patch  
**Date:** 2026-11-30  
**Status:** COMPLETE & VERIFIED

---

## 1. AUDIT SCOPE & DEFECTS IDENTIFIED

An audit of the Sprint 3.4 Operator Booking Request Dashboard (`AdminBookingRequestDetailPage.tsx`, `adminBookingRequest.dto.ts`) against the approved Sprint 3.1 State Machine and Sprint 3.3 backend implementation identified the following compliance gaps:

| # | Area | Defect Found in Sprint 3.4 | Severity | Resolution Applied | Verification Level |
|---|---|---|---|---|---|
| 1 | **Workflow Skipping in UI** | `REQUEST_PAYMENT` was enabled while in `UNDER_VERIFICATION`; `CONFIRM_PAYMENT` and `COMPLETE_FULFILLMENT` were enabled while in `AVAILABILITY_CONFIRMED`; `COMPLETE_FULFILLMENT` was enabled even when `is_payment_confirmed === false`; `REJECT_*` buttons were enabled in `PENDING_REVIEW` (before claim/verification) and disabled in `AVAILABILITY_CONFIRMED` / `AWAITING_CUSTOMER_PAYMENT`. | **CRITICAL** | Replaced UI action button enablement with strict state-machine guards matching Sprint 3.1/3.3 (`canClaim`, `canConfirmAvailability`, `canRequestPayment`, `canConfirmPayment`, `canCompleteFulfillment`, `canReject`, `canCancelOperator`). | Code-inspected; Automated-test verified; API integration verified; Browser/runtime verified |
| 2 | **Fulfillment Form Mandatory Fields** | Modal did not expose editable inputs for `cgv_purchase_at`, `ticket_delivery_at`, or read-only display of `fulfilling_operator_id`, and did not enforce client-side checks for `payment_evidence_ref`, `ticket_delivery_recipient`, `delivery_evidence_ref`, and prior `is_payment_confirmed`. | **HIGH** | Added explicit form inputs for `fulfilling_operator_id` (read-only bound to `X-Operator-Id`), `cgv_purchase_at`, `ticket_delivery_at`, `ticket_delivery_method`, `ticket_delivery_recipient`, `delivery_evidence_ref`, `cgv_booking_ref`, and `payment_evidence_ref`, plus full validation before submission. | Code-inspected; Automated-test verified; API integration verified; Browser/runtime verified |
| 3 | **`payment_evidence_ref` on Fulfillment** | Backend `state_machine.py` (`COMPLETE_FULFILLMENT`) and `operator_service.py` previously dropped `payment_evidence_ref` if passed during `COMPLETE_FULFILLMENT`. | **MEDIUM** | Updated `BookingRequestStateMachineService` and `BookingRequestOperatorService` to preserve and record `payment_evidence_ref` if supplied on `COMPLETE_FULFILLMENT` (after verifying `payment_confirmed_at IS NOT NULL`). | Code-inspected; Automated-test verified; API integration verified |
| 4 | **Confirmation & Request Payment Note Validation** | UI did not pre-validate mandatory `operator_internal_notes` on `CONFIRM_AVAILABILITY` / rejections / cancellation or mandatory `operator_public_notes` on `REQUEST_PAYMENT` / rejections / cancellation, nor pre-select required rejection reason codes. | **MEDIUM** | Added client-side guard checks, `*` required labels, pre-populated reason codes for `REJECT_UNAVAILABLE` (`SEATS_UNAVAILABLE_CGV`) and `REJECT_PRICE_CHANGED` (`CGV_PRICE_DISCREPANCY`), and filtered `CANCEL_OPERATOR` reason codes to backend-allowed values (`CUSTOMER_UNREACHABLE`, `OPERATOR_SLA_TIMEOUT`, and `PAYMENT_UNVERIFIED` only when unpaid in `AWAITING_CUSTOMER_PAYMENT`). | Code-inspected; Automated-test verified; Browser/runtime verified |
| 5 | **Audit Trail & Notes Display Schema Mismatch** | `AdminBookingRequestAuditItemDTO` and detail audit timeline referenced `from_status`/`to_status`/`notes_excerpt` instead of Sprint 3.3 `BookingRequestAuditService` keys (`old_state`, `new_state`, `reason_code`, `operator_internal_notes`, `operator_public_notes`, `customer_notes`), and separated internal vs public notes lacked a dedicated card on the detail view. | **MEDIUM** | Updated `AdminBookingRequestAuditItemDTO` and audit timeline rendering to display canonical `old_state` → `new_state`, `version_id`, `actor_type`/`operator_id`, `reason_code`, and separated `[Nội bộ]` vs `[Gửi khách]` notes, plus added a dedicated Notes Summary Card and full 8-field Fulfillment Evidence Card. | Code-inspected; Browser/runtime verified |

---

## 2. MODIFIED FILES

### Frontend
- `cgv-mcp/frontend/src/features/admin/types/adminBookingRequest.dto.ts`
  - Extended `AdminBookingRequestAuditItemDTO` with canonical Sprint 3.3 audit fields (`old_state`, `new_state`, `version_id`, `actor_type`, `reason_code`, `operator_internal_notes`, `operator_public_notes`, `customer_notes`, `evidence`).
- `cgv-mcp/frontend/src/features/admin/components/AdminBookingRequestDetailPage.tsx`
  - Enforced strict sequential state machine guards on all workflow action buttons.
  - Completed the `COMPLETE_FULFILLMENT` modal form with all 8 contract fields and pre-submission validation.
  - Added clear 409 / 403 / 401 error surfacing and manual refresh (`↻ Tải lại`) control.
  - Separated internal vs public notes card and updated audit trail timeline rendering.
- `cgv-mcp/frontend/tests/operatorBookingRequestDashboard.test.tsx`
  - Added tests 7 and 8 covering strict skip prevention across states and full sequential workflow submission with all 8 mandatory fulfillment fields.

### Backend
- `cgv-mcp/src/app/services/booking_requests/state_machine.py`
  - Propagated `payment_evidence_ref` in `COMPLETE_FULFILLMENT` (`ValidatedOperatorTransition` and audit `fulf_evidence`).
- `cgv-mcp/src/app/services/booking_requests/operator_service.py`
  - Persisted `record.payment_evidence_ref` when provided on `COMPLETE_FULFILLMENT`.
- `cgv-mcp/tests/test_sprint3_3_booking_request_unit.py`
  - Added 5 Sprint 3.4.1 mandatory unit tests (tests 31–35) for invalid skip transitions and valid sequential workflow.
- `cgv-mcp/tests/test_sprint3_3_booking_request_api.py`
  - Added `test_sprint3_4_1_api_state_machine_and_fulfillment_contract` verifying end-to-end API rejections (no mutation) and sequential completion.

---

## 3. ARCHITECTURAL & CONSTRAINT COMPLIANCE

- **No UI redesign:** Preserved the exact Sprint 3.4 layout, components, routing (`/admin/booking-requests`, `/admin/booking-requests/:requestId`), and `AdminAuthContext` RAM-only storage. *(Code-inspected & Browser/runtime verified)*
- **No database schema changes or migrations:** Alembic head remains `0009_align_booking_requests_sprint3_3_fields`. *(Code-inspected & API integration verified)*
- **No destructive DB operations:** All API and browser verification ran against temporary isolated PostgreSQL schemas (`test_s33_*` and `verify_s341_62d4c978`) that were dropped after verification; development schema untouched. *(API integration verified & Browser/runtime verified)*
- **Immutable Agreed Pricing & Sweet Box Pair Semantics:** Verified in detail view (`00100101` at `80.000 đ` + Sweet Box pair `[01200701+01200801]` at `280.000 đ` = `360.000 đ`, vs CGV `385.000 đ`, diff `-25.000 đ`) with zero client-side recalculation. *(Automated-test verified & Browser/runtime verified)*
- **Zero Automated CGV Purchase / No Payment Gateway / No Seat Locking:** All verification and payment checks remain strictly manual and operator-controlled. *(Code-inspected & Browser/runtime verified)*
