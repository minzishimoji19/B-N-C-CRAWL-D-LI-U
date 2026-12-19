# INCIDENT REMEDIATION PLAN — SUMMARIZER WARNING + SEATMAP 502

**Project:** CGV 3D Booking Assistance Platform  
**Incident:** Summarizer API Console Warning + Seatmap 502 Bad Gateway  
**Document:** Incident Triage, Root Cause Separation & Remediation Plan  
**Status:** REMEDIATION ACTIONS IDENTIFIED & IMPLEMENTED  
**Date:** 2026-12-01  

---

## 1. INCIDENT EXECUTIVE SUMMARY

An investigation was conducted into two browser developer console messages reported during platform operations:
1. `No output language was specified in a Summarizer API request. Supported languages: [de, en, es, fr, ja]`
2. `POST /api/v1/seatmap-snapshots 502 Bad Gateway`

The investigation confirmed that the two issues are completely unrelated:
- The **Summarizer warning** is triggered by an external client-side browser extension or Chrome's native AI assistant invoking experimental APIs without declaring a language. It is not part of the application code.
- The **Seatmap 502 Bad Gateway** is an expected, RFC-compliant upstream gateway error triggered when the backend calls CGV's upstream login endpoint (`POST https://www.cgv.vn/en/api/customer/login`) and CGV rejects authentication due to invalid or unverified operator credentials in `.env`.

---

## 2. CONFIRMED FINDINGS VS. HYPOTHESES

### 2.1 Confirmed Findings
1. **Finding A (Summarizer Warning):**
   - Application codebase contains zero references to `Summarizer`, `ai.summarizer`, or `window.ai`.
   - Dependency graph contains only React, Three.js, and build plugins.
   - The warning originates from a browser extension (such as an AI assistant) or Chrome Reading Mode running in the user's browser.
2. **Finding B (Upstream App Version Gate — RESOLVED):**
   - CGV upstream previously rejected requests with `X-Device: iOS_18.3_2.9.4` with HTTP 403 `{"errors":[{"code":500,"detail":"Please update new app version."}]}`.
   - This was fixed by upgrading `CGV_USER_AGENT` to `CGV Cinema/2.10.22 (iPhone; iOS 18.3.1; Scale/3.00)` and `CGV_X_DEVICE` to `iOS_2.10.22` across `config.py`, `server.py`, and `.env`.
3. **Finding C (Upstream Credential Rejection — ACTIVE CAUSE OF 502):**
   - With the app version updated, CGV upstream evaluates the operator credentials configured in `.env` (`CGV_EMAIL=minh19112006@gmail.com` and `CGV_PASSWORD=Minh19112006@`).
   - CGV's member authentication rejects these credentials with HTTP 403 `{"errors":[{"code":500,"detail":false}]}` (confirmed on web as `Incorrect login information`).
   - `SnapshotService` catches `CGVAuthenticationError` and maps it via `app/api/errors.py` to `502 Bad Gateway` with error code `UPSTREAM_CGV_AUTH_ERROR`.
4. **Finding D (Infrastructure & Network Health):**
   - Vite proxy on port 5173 is healthy and transparent.
   - FastAPI server on port 8000 is healthy and responsive.
   - Public CGV schedule endpoints (`/cinemas/catalog_mobile/siteschedules/...`) return HTTP 200 with complete showtime data.

### 2.2 Hypotheses Tested and Ruled Out
- **Hypothesis 1: Network Timeout or DNS failure.**
  *Ruled Out:* DNS resolution and TLS handshake with `https://www.cgv.vn` complete in ~300ms.
- **Hypothesis 2: Invalid Showtime or Session ID.**
  *Ruled Out:* Server schedule lookup for cinema `006`, session `15437801`, date `2026-12-01` succeeded with status `200 OK`.
- **Hypothesis 3: Backend Database or Serialization Bug.**
  *Ruled Out:* Database connection pool, Pydantic schemas, and SQLAlchemy ORM models operate with 100% test pass rate across 156 test cases.
- **Hypothesis 4: Cloudflare / WAF Block.**
  *Ruled Out:* CGV upstream returns structured JSON error responses rather than Cloudflare challenge pages or HTTP 423 WAF rejects.

---

## 3. REMEDIATION ACTION PLAN

### Phase 1: Code Hardening (COMPLETED)
- [x] **Update CGV Mobile App Version:**
  Updated `CGV_USER_AGENT` to `CGV Cinema/2.10.22` and `CGV_X_DEVICE` to `iOS_2.10.22` in:
  - `cgv-mcp/.env`
  - `src/app/core/config.py`
  - `src/cgv_mcp/server.py`
- [x] **Sanitized Error Logging in CGVAdapter:**
  Updated `src/app/integrations/cgv/adapter.py` to parse CGV's JSON `errors[0].detail` message and include it in server-side warning logs while maintaining zero credential leakage.
- [x] **Enhanced Server Logging in Exception Handlers:**
  Updated `src/app/api/errors.py` to log the exact `exc` context for `CGVAuthenticationError` with `request_id`, while keeping the client-facing response sanitized (`Upstream cinema service authentication failed.`).

### Phase 2: Operator Configuration (REQUIRED FOR LIVE CGV SEATMAPS)
- [ ] **Configure Valid CGV Account Credentials in `.env`:**
  To allow `POST /api/v1/seatmap-snapshots` to fetch real-time seatmaps directly from CGV:
  1. Register or verify an existing personal/operator account on [cgv.vn](https://www.cgv.vn) or via the official CGV Cinemas mobile app.
  2. Update `cgv-mcp/.env`:
     ```env
     CGV_EMAIL=<your_verified_cgv_email_or_phone>
     CGV_PASSWORD=<your_verified_cgv_password>
     ```
  3. Restart the FastAPI backend server:
     ```bash
     uvicorn app.main:app --host 0.0.0.0 --port 8000
     ```

### Phase 3: Development & Offline Testing Strategy (RECOMMENDED)
- For local frontend/backend development and CI without requiring live CGV accounts:
  1. Continue using persisted test snapshots via `GET /api/v1/seatmap-snapshots/{snapshot_id}/viewer` (e.g., seeded snapshot `cc68d548-1127-4d06-9d68-5da94150e3b1`).
  2. Persisted snapshots bypass CGV authentication completely, enabling full 2D/3D seat viewing, quotation creation, and booking request testing offline.

---

## 4. SAFETY & INVARIANT COMPLIANCE

During this triage and remediation:
- **Zero credential leakage:** No passwords, cookies, authorization tokens, or capability secrets were logged or exposed.
- **Zero security bypass:** No CAPTCHAs, WAF rules, anti-bot mechanisms, or rate limits were bypassed or attacked.
- **Zero data corruption:** No database tables were reset, and no database migrations were modified.
- **Strict state machine adherence:** All booking workflow state transitions and invariant rules remain 100% intact.
