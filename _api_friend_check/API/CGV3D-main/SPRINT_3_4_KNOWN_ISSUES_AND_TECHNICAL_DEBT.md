# SPRINT 3.4 — KNOWN ISSUES AND TECHNICAL DEBT

**Project:** CGV 3D Booking Assistance Platform  
**Sprint:** 3.4  
**Date:** 2026-11-27  
**Status:** DOCUMENTED

---

## 1. KNOWN ISSUES & LIMITATIONS

1. **Large JavaScript Bundle Chunk (> 500 kB):**
   - *Observation:* Vite emits a warning during build: `dist/assets/index-CywzHk18.js (1,167 kB)` exceeds 500 kB.
   - *Cause:* Three.js, React Three Fiber, and Drei are bundled into the primary chunk alongside admin dashboard components.
   - *Impact:* Minimal for operator desktop environments with high-speed internet, but increases initial load time.
   - *Recommendation for Sprint 4:* Implement dynamic imports / React `lazy()` for `/admin/quotes` and `/admin/booking-requests` to code-split operator views from the customer 3D viewer.

2. **Operator ID Selection is Manual in Frontend:**
   - *Observation:* The dashboard provides a dropdown to select from `APPROVED_OPERATOR_IDS` (`op_minh_01`, `op_linh_hn`, etc.) rather than deriving it from an SSO/OAuth JWT token.
   - *Cause:* Sprint 3.3 perimeter authentication uses a shared `ADMIN_API_KEY` with operator identity provided via `X-Operator-Id`.
   - *Impact:* Operators must select their assigned shift ID.
   - *Recommendation for Future Sprints:* Integrate an enterprise SSO/OIDC provider when scaling to external multi-team call centers.

---

## 2. TECHNICAL DEBT & ARCHITECTURAL CONTINUITY

1. **Live Polling / WebSockets for SLA Timers:**
   - *Current Implementation:* The dashboard provides a manual "Làm mới dữ liệu" button and fetches live SLA overdue indicators on mount and filter changes.
   - *Recommendation:* Introduce an automated polling loop or WebSocket event stream (e.g. Server-Sent Events `/api/v1/admin/events`) so incoming customer requests and approaching SLA deadlines ring audible or visual alerts in real-time.

2. **Audit Trail Detail Inspection:**
   - *Current Implementation:* Displays summary transitions, actions, reasons, and notes excerpts.
   - *Recommendation:* Add an expandable JSON inspector for rich metadata payloads stored in audit events.
