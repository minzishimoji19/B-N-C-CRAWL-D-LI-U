# SPRINT 3.3 — KNOWN ISSUES AND TECHNICAL DEBT

**Project:** CGV 3D Booking Assistance Platform (`cgv-mcp`)  
**Sprint:** 3.3  
**Date:** 2026-11-27

---

## 1. INTENTIONAL MVP ARCHITECTURAL BOUNDARIES

1. **Shared Admin API Key vs. Individual Operator Non-Repudiation:**
   - Operators authenticate perimeter access with `X-Admin-Api-Key` and supply `X-Operator-Id` validated against `Settings.APPROVED_OPERATOR_IDS`.
   - As required by Sprint 3.1 & Sprint 3.3 §5.2, this provides **MVP workflow attribution** (`assigned_operator_id`, `fulfilling_operator_id`, and `audit_trail` entries) and prevents arbitrary string injection or cross-ID fulfillment mismatch within a request, **not** cryptographic individual non-repudiation (anyone holding `ADMIN_API_KEY` can supply any whitelisted operator ID). Individual operator accounts with OIDC/JWT + MFA remain scheduled for Phase 4.
2. **Legacy Quote Acceptance Endpoint (`POST /api/v1/quotes/{quote_id}/accept`) Backward Compatibility:**
   - Sprint 3.1 design proposed hard-failing `POST /api/v1/quotes/{quote_id}/accept` with `422`, whereas Sprint 3.3 §9.3 & §10 explicitly require keeping all Sprint 2.6 and 2.7 tests passing without modification (`test_sprint2_6_pricing_and_quotes.py` and `test_sprint2_7_admin_quotes.py` directly invoke `POST /api/v1/quotes/{quote_id}/accept`).
   - **Resolution:** Marked `POST /api/v1/quotes/{quote_id}/accept` `deprecated=True` in OpenAPI and attached RFC-compliant `Deprecation: true` and `Link: </api/v1/booking-requests>; rel="successor-version"` headers. All Sprint 3 customer workflows use `POST /api/v1/booking-requests`, which strictly requires `quote_status == 'OFFERED'`.
3. **Passive / On-Demand Expiration & SLA Evaluation (No Background Scheduler):**
   - Per Sprint 3.3 §8 & §10, no Redis, Celery, or background cron workers were introduced.
   - Multi-stage SLA overdue flags (`is_claim_overdue`, `is_verification_overdue`, `is_payment_overdue`, `is_fulfillment_overdue`) are computed dynamically at read/query time, and expired `idempotency_records` rows are purged opportunistically upon retry or can be batch-cleaned in a future maintenance job (`DELETE FROM idempotency_records WHERE expires_at < NOW()`).
4. **In-Memory Rate Limiter Scope:**
   - Existing quote rate limiting uses process-local sliding-window memory buckets suitable for single-instance MVP deployment; multi-worker horizontal scaling in Phase 4 should move rate limiting to reverse-proxy/API-gateway level.
5. **Manual Payment & Manual CGV Fulfillment (By Charter):**
   - No automated payment gateway webhooks or automated CGV seat holds/purchases exist by design. Seats confirmed in `AVAILABILITY_CONFIRMED` remain unreserved on CGV until the operator manually completes purchase after `CONFIRM_PAYMENT`.

---

## 2. UNRESOLVED DEFECTS IN SPRINT 3.3 SCOPE

- **None.** All Sprint 3.2 schema omissions (`payment_requested_at`, `fulfilled_at`, `cancellation_reason_code`, `payment_evidence_ref`, `delivery_evidence_ref`, `agreed_comparison_status`, and lookup indexes) were resolved cleanly via forward migration `0009_align_booking_requests_sprint3_3_fields.py`.
- Minor third-party test warning: Starlette/FastAPI `TestClient` emits a pre-existing `StarletteDeprecationWarning` regarding `httpx` in `test_foundation.py` (unrelated to Sprint 3.3).

---

## 3. NEXT STEPS (SPRINT 3.4 READINESS)

The backend domain services, PostgreSQL schema (`0009`), concurrency locks, audit trail, and REST APIs for both Customer and Operator Booking Request workflows are complete and ready for Sprint 3.4 (Customer Booking Request UI & Operator Booking Request Dashboard Integration).
