# SPRINT 3.4 — API INTEGRATION REPORT

**Project:** CGV 3D Booking Assistance Platform  
**Sprint:** 3.4  
**Scope:** Frontend-Backend API Integration  
**Status:** VERIFIED

---

## 1. INTEGRATION OVERVIEW

The Operator Booking Request Dashboard integrates directly with the Sprint 3.3 backend REST API endpoints hosted under `/api/v1/admin/booking-requests`. All interactions adhere to the approved API envelope format `{ data, meta }` and standard error envelopes `{ error, meta }`.

---

## 2. ENDPOINT SPECIFICATIONS & CONTRACT MAPPING

### 2.1 Fetch Booking Requests List
- **Method / Path:** `GET /api/v1/admin/booking-requests`
- **Headers:**
  - `X-Admin-Api-Key`: `<RAM_STORED_ADMIN_KEY>`
- **Query Parameters:**
  - `page`: integer (default 1)
  - `page_size`: integer (default 15)
  - `status`: optional `BookingRequestStatus` enum string
  - `is_overdue`: optional boolean string (`true`)
  - `search`: optional substring search (matches request ID, customer name, phone, booking ref, seat identity)
  - `sort_by`: `created_at` | `updated_at` | `selling_total`
  - `sort_order`: `desc` | `asc`
- **Response Mapping:**
  - Deserialized into `AdminBookingRequestListDataDTO`.
  - Items parsed as `AdminBookingRequestSummaryDTO[]`.
  - Customer phone and email are verified to contain masked strings (`091****678`).

### 2.2 Fetch Booking Request Detail
- **Method / Path:** `GET /api/v1/admin/booking-requests/{request_id}`
- **Headers:**
  - `X-Admin-Api-Key`: `<RAM_STORED_ADMIN_KEY>`
- **Response Mapping:**
  - Deserialized into `AdminBookingRequestDetailDTO`.
  - Unmasked `customer_contact` object rendered in Customer Information card.
  - Multi-stage SLA deadlines rendered in SLA Monitoring panel.
  - Snapshot context and parent quote ID mapped to Showtime Context card.
  - `audit_trail` array mapped into chronological timeline entries.

### 2.3 Status Transition & Workflow Actions
- **Method / Path:** `PATCH /api/v1/admin/booking-requests/{request_id}/status`
- **Headers:**
  - `X-Admin-Api-Key`: `<RAM_STORED_ADMIN_KEY>`
  - `X-Operator-Id`: `<SELECTED_OPERATOR_ID>` (e.g. `op_minh_01`)
- **Request Body (`AdminBookingRequestStatusUpdateRequest`):**
  ```json
  {
    "expected_version_id": 1,
    "action": "COMPLETE_FULFILLMENT",
    "new_status": "FULFILLED",
    "cgv_booking_ref": "CGV-HN-20261127-99128",
    "cgv_purchase_at": "2026-11-27T12:00:00Z",
    "fulfilling_operator_id": "op_minh_01",
    "ticket_delivery_method": "ZALO",
    "ticket_delivery_at": "2026-11-27T12:05:00Z",
    "ticket_delivery_recipient": "0912345678",
    "delivery_evidence_ref": "MSG-ZALO-981248",
    "payment_evidence_ref": "FT260589123456",
    "operator_internal_notes": "All seats confirmed and tickets delivered.",
    "operator_public_notes": "Ve cua quy khach da duoc gui qua Zalo."
  }
  ```
- **Error Handling:**
  - `401 Unauthorized`: Triggers automatic logout and returns user to AdminApiKeyPrompt.
  - `409 Conflict`: Handled gracefully, warning the operator that another operator has modified the record, preventing stale overwrites.
  - `422 Unprocessable Entity`: Field validation messages displayed inline within the modal.

---

## 3. HTTP CLIENT EXTENSION

The core `ApiClient` (`cgv-mcp/frontend/src/lib/api/apiClient.ts`) was extended to support typed `PATCH` requests:
```typescript
public async patch<T, B = unknown>(
  path: string,
  body: B,
  options?: ApiRequestOptions,
): Promise<ApiSuccessResult<T>> {
  return this.request<T>("PATCH", path, body, options);
}
```
All query parameters and headers are safely encoded, and security capability tokens are automatically redacted from error messages.
