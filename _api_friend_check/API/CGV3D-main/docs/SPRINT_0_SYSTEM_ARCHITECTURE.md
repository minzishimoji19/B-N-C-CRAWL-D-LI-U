# SPRINT 0 — SYSTEM ARCHITECTURE DESIGN: CGV 3D BOOKING ASSISTANCE PLATFORM

**Document ID:** `ARCH-CGV3D-SPRINT0`  
**Version:** `1.3.0`  
**Date:** `2026-11-22`  
**Role:** Senior Software Architect & Application Security Engineer  
**Status:** `Architecture Approved — Final Technical Specification`

> **Implementation Notice:** This document is the authoritative architecture, security, and technical specification for the CGV 3D MVP. Security controls, adapters, and business workflows described herein are **architectural requirements** scheduled for implementation and verification in Sprint 1 and Sprint 2; they must not be treated as already implemented in application code until verified by automated and manual tests.

---

## Change Log

| Version | Date | Author | Summary of Architectural & Security Updates |
|---|---|---|---|
| `1.0.0` | `2026-11-22` | Senior Software Architect | Initial Sprint 0 system architecture specification based on `cgv-mcp` repository audit and live payload analysis (`seatmap_result.json`). |
| `1.1.0` | `2026-11-22` | Senior Software Architect & AppSec Engineer | Integrated confirmed owner decisions (ADR-05 fixed delta pricing, ADR-06 adult U22 baseline, ADR-07 per-seat Sweet Box pricing, ADR-08 overlap warning). Hardened security models (ADRs 02, 03, 04, 09, 10). |
| `1.2.0` | `2026-11-22` | Senior Software Architect & AppSec Engineer | **Technical Corrections & Standardization:**<br>**1. HTTP Timeout & CGV Adapter (ADR-02, Sec 5.2.C):** Clarified socket-phase limits (`connect`, `read`, `write`, `pool`) vs. operation deadlines (`asyncio.timeout(15.0)`). Standardized `CGVAdapter` using shared `httpx.AsyncClient` reusing HMAC logic and models from `cgv_mcp`.<br>**2. Bounded Retry Policy (ADR-02, Sec 5.2.C, Sec 12):** Standardized retry definitions: 1 initial attempt + max 2 retries (3 total attempts) with jittered exponential backoff on transient idempotent failures.<br>**3. Idempotency & Race Handling (Sec 8.3):** Defined canonical payload hashing across business fields and duplicate submission resolution via `UNIQUE(idempotency_key)` and `IntegrityError` replay.<br>**4. Price Synchronization & Version Mismatch Detection (Sec 6.1, Sec 8.2):** Architected and specified `pricing_rule_version` validation preventing silent price alterations between seat-map display and request submission (HTTP 409 `PRICING_RULE_VERSION_MISMATCH` with customer re-confirmation workflow).<br>**5. Booking Status & Final Price Governance (Sec 7.2, Sec 8.4):** Defined constraints where `CONFIRMED` requires `final_confirmed_total_vnd >= 0` and live recheck evidence, `COMPLETED` preserves confirmed totals, and adjustments require audit logs.<br>**6. Repository Status Reflection (Sec 2.1):** Documented Sprint 0 code changes in `server.py`, `models.py`, `__init__.py`, and config files vs. planned Sprint 1 additions.<br>**7. Open Questions Section (Sec 14.3):** Added dedicated section for remaining operational decisions. |
| `1.3.0` | `2026-11-22` | Senior Software Architect & AppSec Engineer | **Final Architecture Consistency Patch:**<br>**1. Global Pricing Rule Versioning (ADR-05, Sec 6, 7.2, 8.2):** Adopted a single centralized `pricing_rule_version` incremented atomically whenever any category delta changes. Replaced independent row revision counters in `PRICING_RULES` with `applied_global_version`. Standardized API contracts, snapshots, and 409 mismatch logic to compare against this single global version.<br>**2. Enhanced SeatMapSnapshot Historical Price Comparison (Sec 7.1, 7.2, 8.2):** Expanded `seatmap_snapshots` with `pricing_rule_version`, `category_deltas_json`, `pricing_calculated_at`, and structured `normalized_grid_json` separating raw CGV seat data from calculated display pricing, enabling exact reproduction of customer-viewed prices during version mismatch dialogs and audit.<br>**3. Standardized Retry & Deadline Semantics (ADR-02, Sec 5.2.C, Sec 12, Sec 9.3):** Clarified that `asyncio.timeout(15.0)` applies to each individual HTTP network attempt, not the multi-attempt operation as a whole. Documented jittered backoffs ($0.5\text{s} \pm 0.1\text{s}$, $1.5\text{s} \pm 0.2\text{s}$) between attempts, resulting in a bounded worst-case upstream cumulative duration of ~47.3s across 1 initial attempt + max 2 retries (max 3 total attempts). Reaffirmed that non-idempotent operations (`login`) are never retried on network timeout.<br>**4. Corrected High-Level Architecture Diagram (Sec 9.1):** Established `CGVAdapter` as the sole asynchronous HTTP transport communicating with CGV APIs (`httpx.AsyncClient`). Positioned `cgv_mcp` strictly as an in-process helper library for HMAC signatures and Pydantic models with no direct HTTP transport routing in production.<br>**5. Status & Consistency Audit:** Audited document terminology to cleanly separate verified Sprint 0 code changes, approved architectural requirements, and planned Sprint 1 implementations. |

---

## 1. Executive Summary

This document defines the production target architecture for **CGV 3D**, an independent ticket-booking assistance web application operated by the project owner. Unlike an automated ticketing gateway, CGV 3D operates as a **concierge booking assistance platform**:

1. **Customer Experience:** Visitors browse real CGV movies, cinemas, and showtimes without registering an account, inspect real auditorium seat availability in an interactive 3D WebGL view (Three.js / React Three Fiber), compare the original adult CGV ticket price with the owner's selling price side-by-side, select desired seats (including seats that already have a pending local request from another customer, accompanied by a clear warning), and submit a non-binding **Booking Request** using only their name and contact details.
2. **Owner Concierge Workflow:** The project owner reviews incoming booking requests in a secured **Admin Dashboard**, triggers a cache-bypassing live server-side seat-availability and price recheck against CGV, contacts the customer directly, personally executes the ticket purchase using the owner's private CGV account outside the application, records the manually confirmed final total, and delivers the ticket.

### Core Architectural Principles

- **Strict In-Memory Credential & Session Isolation:** All CGV account credentials (`CGV_EMAIL`, `CGV_PASSWORD`) and mobile signing secrets (`CGV_SIGNATURE_SECRET_KEY`) are loaded strictly from server-side environment variables. Active CGV session artifacts (`U-Token`, `access_token`, `customer_id`) are held **exclusively in backend process memory** and are never persisted to PostgreSQL, logged, or transmitted to any frontend client.
- **Direct Internal Reuse of `cgv_mcp` (No Production MCP Server):** The existing `cgv_mcp` Python package is reused internally as an in-process library (`cgv_mcp.server` and `cgv_mcp.models`) behind the backend's CGV Integration Layer. The `FastMCP` stdio server (`serve()`) is never exposed in production.
- **Non-Locking Seat Requests & Dual-Status Transparency:** Selecting a seat or submitting a booking request does not hold or lock inventory on CGV. Every seat slot independently reports its authoritative **CGV Status** (`AVAILABLE`, `SOLD`, `UNKNOWN`) alongside its **Local Request Status** (`NONE`, `PENDING_REQUEST`).
- **Server-Validated Snapshots & Centralized Delta Pricing:** The booking submission API never trusts client-submitted seat prices or raw availability claims. It validates requested seats against a server-persisted `SeatMapSnapshot` (`seatmap_snapshot_id`) within a strict freshness window, verifies that the centralized `pricing_rule_version` has not drifted, calculates `owner_selling_price_vnd = cgv_original_price_vnd + configured_delta_vnd` per seat on the server, and stores an immutable pricing snapshot inside an idempotent database transaction.

---

## 2. Existing Repository Audit & Sprint 0 Baseline

An exhaustive code-level inspection of `c:\Users\anhsp\OneDrive\Desktop\ĐẶT VÉ 3D\cgv-mcp` was conducted against the actual source files and live API captures (`test_cgv_api.py`, `test_seatmap.py`, and `seatmap_result.json`).

### 2.1 Package Structure & Actual Modifications Applied in Sprint 0

To ensure strict factual accuracy, the architecture distinguishes between original clone files, modifications already applied during Sprint 0 security hardening, and modules scheduled for Sprint 1:

```text
cgv-mcp/
├── .env                        # Local runtime secrets (gitignored, CREATED in Sprint 0)
├── .env.example                # Safe environment variable template (CREATED in Sprint 0)
├── .gitignore                  # Excludes .env, .venv, seatmap_result.json, logs (MODIFIED in Sprint 0)
├── .python-version             # Python 3.13
├── pyproject.toml              # Added httpx>=0.27.2 & python-dotenv>=1.0.1 (MODIFIED in Sprint 0)
├── requirements.txt            # Legacy httpx==0.27.2 pin
├── uv.lock                     # Locked dependency graph (Python >=3.13)
├── README.md                   # Repository overview
├── test_cgv_api.py             # Verified live test script for get_cinema_schedules
├── test_seatmap.py             # Verified live test script for login + get_seatmap
├── seatmap_result.json         # Verified live seat-map capture (12 rows, 134 seats, 70 placeholders)
├── docs/
│   └── SPRINT_0_SYSTEM_ARCHITECTURE.md # (CREATED in Sprint 0, updated to v1.2.0)
└── src/
    └── cgv_mcp/
        ├── __init__.py         # Removed top-level serve() blocking import (MODIFIED in Sprint 0)
        ├── models.py           # Made Special.title: Optional[str] = None (MODIFIED in Sprint 0)
        └── server.py           # Externalized secrets, added get_signature_secret_key(),
                                # removed stdout print(), added safe logging (MODIFIED in Sprint 0)
```

### 2.2 Evaluation of All 10 Existing MCP Tools

In `src/cgv_mcp/server.py`, `@mcp.tool()` from `mcp.server.fastmcp` attaches tool metadata to standard Python functions without altering their direct callability. However, notice that every function in `src/cgv_mcp/server.py` calls top-level synchronous `httpx.get(...)` or `httpx.post(...)` directly without passing a `timeout` argument and without connection pooling.

| # | Function Name | Upstream CGV Endpoint & Method | Auth Required | Verification Status | MVP Disposition |
|---|---|---|---|---|---|
| 1 | `get_cinema_list()` | `GET /api/cinema/list` | None (`User-Agent` only) | **Implemented & Tested** (Returns 33 city groups, 86 cinemas with `Special.title: Optional[str] = None`) | **Required for MVP** |
| 2 | `get_movie_list()` | `GET /api/movie/listSneakShow` | None (`User-Agent` only) | **Implemented & Tested** (Returns 50 active/sneak-show movies with SKUs and thumbnails) | **Required for MVP** |
| 3 | `get_movie_schedules(sku, date)` | `GET /cinemas/catalog_mobile/movieSchedules/sku/{sku}/date/{date}` | None (`User-Agent` only) | **Implemented & Tested** (Date format: `DDMMYYYY`, returns nested locations $\rightarrow$ cinemas $\rightarrow$ sessions) | **Required for MVP** |
| 4 | `get_cinema_schedules(cinema_id, date)` | `GET /cinemas/catalog_mobile/siteschedules/id/{cinema_id}/date/{date}` | None (`User-Agent` only) | **Implemented & Tested** (Date format: `DDMMYYYY`, returns movies $\rightarrow$ languages $\rightarrow$ sessions) | **Required for MVP** |
| 5 | `login(email, password)` | `POST /api/customer/login` | `X-Device` + HMAC signature of `{email}{password}` | **Implemented & Tested** (Returns `LoginResponse` with `access_token` and `entity_id`) | **Required for MVP** (Server-side owner in-memory session only) |
| 6 | `get_seatmap(cinema_id, customer_id, u_token, date, session_id)` | `POST /api/ticket/seatmap` | `U-Token` + `X-Device` + HMAC signature of `{cinema_id}{session_id}{customer_id}` | **Implemented & Tested** (Date format: `YYYYMMDD`, returns `SeatMapResponse`) | **Required for MVP** |
| 7 | `get_info_concession(...)` | `POST /api/ticket/getInfoConcession` | `X-Device` + `customer_id` | **Implemented but Not Tested** (Date format: `DD/MM/YYYY`) | **Not Needed for MVP** |
| 8 | `get_profile(profile_id, access_token)` | `GET /api/customer/profile/id/{profile_id}` | `U-Token` + `X-Device` | **Implemented but Not Tested** | **Not Needed for MVP** |
| 9 | `add_tickets(...)` | `POST /api/ticket/addTickets` | `U-Token` + `X-Device` | **Not Working / Uncertain** (Explicitly marked broken in `README.md`; form-encoding fails on nested `ticket` list) | **Excluded from MVP** (Prohibited by non-transactional constraint) |
| 10 | `book_order_by_compound(...)` | `POST /api/ticket/bookOrderByCompound` | `U-Token` + `X-Device` + HMAC signature | **Not Working / Uncertain** (Explicitly marked broken in `README.md`) | **Excluded from MVP** (Prohibited by manual owner booking constraint) |

### 2.3 Verified Data Structures & Live Payload Findings

Inspection of `src/cgv_mcp/models.py` and the captured showtime payload in `seatmap_result.json` established five critical domain findings:

1. **Date Format Heterogeneity Across CGV Endpoints:**
   - `get_movie_schedules` and `get_cinema_schedules` require `DDMMYYYY` (e.g., `22112026`), while returning `Schedule.date` in `YYYY-MM-DD` (e.g., `"2026-11-22"`).
   - `get_seatmap` requires `YYYYMMDD` (e.g., `20261122`).
   - *Architectural Requirement:* The backend API exposes only ISO-8601 dates (`YYYY-MM-DD`) and performs format translation internally inside the CGV Integration Layer.
2. **2D Auditorium Grid & Placeholder Preservation (`seatmap_result.json`):**
   - `SeatMapResponse.data` contains 12 `SeatRow` objects (`label`: `"A"` through `"M"`, omitting `"I"`).
   - Every `SeatRow.seats` array contains 17 slot elements representing the fixed 17-column horizontal grid of the auditorium (204 total grid positions: 134 actual seats and 70 aisle/gap placeholders).
   - **Aisles and Physical Gaps:** Represented by placeholder objects `{"col": "", "row": ""}` where `Seat.id is None`. These placeholders **must be preserved** in the normalized grid so the 3D auditorium places seats at their exact physical column coordinates.
   - **Actual Seats:** Objects where `Seat.id is not None` (e.g., `"id": "10"`). In live CGV payloads, `Seat.row` and `Seat.col` are empty strings (`""`); the row identifier is `SeatRow.label`, the seat number within the row is `Seat.id` (forming seat code `A10`, `L8`, etc.), the unique area identifier is `Seat.areanumber` (e.g., `"01200401"`), and the 0-based column index (`grid_col_index`) is the slot's index inside `SeatRow.seats`.
3. **Verified Raw Seat Status Values:**
   - `"Empty"` (105 seats in capture) $\rightarrow$ Maps to normalized `cgv_status = "AVAILABLE"`.
   - `"Sold"` (29 seats in capture) $\rightarrow$ Maps to normalized `cgv_status = "SOLD"`.
   - Any other, null, or unrecognized status string $\rightarrow$ Maps conservatively to `cgv_status = "UNKNOWN"` and is marked non-selectable.
4. **Verified Seat Categories, `couple_code`, and Per-Seat `real_price` vs. Pair `price`:**
   - Observed categories in `seatmap_result.json`:
     - `"Standard"` (`seat_type_color: "#ab9c90"`, `ticket_type_code: "01"`, `combo: 1`, `couple_code: null`, `price: 79000`, `real_price: 79000`, `price_u22: 70000`).
     - `"VIP"` (`seat_type_color: "#914453"`, `ticket_type_code: "11"`, `combo: 1`, `couple_code: null`, `price: 79000`, `real_price: 79000`, `price_u22: 70000`).
     - `"Sweet Box"` (`seat_type_color: "#da1b68"`, `ticket_type_code: "03"`, `combo: 2`, `couple_code: "82"`, `price: 302000`, `real_price: 151000`, `price_u22: 192000`).
   - **Sweet Box Per-Seat vs. Pair Pricing:** On every individual `Sweet Box` seat object, `price` (`302000`) is the combined price for the two-seat pair, whereas `real_price` (`151000`) is the true individual per-seat adult price ($302,000 / 2 = 151,000$).
   - **Raw `price_u22` Field:** Although raw CGV seat objects include `price_u22` (under-22 discounted price), it is ignored by MVP pricing calculations per **ADR-06** so that all public comparisons use the consistent adult price baseline (`real_price`).

---

## 3. Architecture Decisions (Confirmed ADRs)

All product, architectural, and security decisions below have been confirmed and represent binding requirements for Sprint 1.

| Decision ID | Decision Title | Confirmed Architectural Requirement | Rationale & Enforcement |
|---|---|---|---|
| **ADR-01** | **Internal Library Reuse of `cgv-mcp`** | Reuse `cgv_mcp.models` and `cgv_mcp.server.generate_signature` / endpoint paths internally within FastAPI; never run `FastMCP` (`serve()`) in production. | Eliminates stdio IPC overhead, prevents public exposure of MCP tools, and preserves the verified HMAC-SHA256 signing logic and Pydantic models. |
| **ADR-02** | **HTTP Client Timeouts, Per-Attempt Deadlines & Bounded Retries** | Implement `CGVAdapter` using a shared `httpx.AsyncClient` with explicit socket-phase timeouts (`connect=5.0s`, `read=10.0s`, `write=5.0s`, `pool=5.0s`) and wrap each individual HTTP network attempt in a **15.0-second attempt deadline** (`asyncio.timeout(15.0)`). Bound retries to 1 initial attempt + max 2 retries (total 3 attempts) with jittered exponential backoff (0.5s, 1.5s) between attempts on transient idempotent read failures only, bounding cumulative upstream latency to ~47.3s. Max 1 re-login attempt on confirmed auth expiry. Non-idempotent operations (`login`) are never retried on network timeout. | In `httpx`, per-phase timeouts do not enforce an overall deadline across chunks or phases. Running synchronous functions in worker threads does not enforce HTTP timeouts. A dedicated async adapter with pooled client and explicit per-attempt deadline wrappers is required. Multi-attempt operations are bounded by retry limits, not a false 15s total claim. |
| **ADR-03** | **In-Memory-Only Server-Side Owner CGV Session** | Keep the project owner's CGV session (`U-Token` / `access_token` and `customer_id`) **exclusively in backend process memory**. Do **not** persist CGV tokens or `customer_id` in PostgreSQL. Re-login automatically using `.env` credentials on process start or token expiry under an `asyncio.Lock()`. | Eliminates the risk of database token leakage. MVP operates as a single backend process (`--workers 1`) for coherent in-memory session state. |
| **ADR-04** | **Short-Lived Cache vs. Persisted Seat-Map Snapshots** | Distinguish the short-lived seat-map cache (TTL 30–45s to shield CGV from traffic spikes) from persisted `SeatMapSnapshot` records (`seatmap_snapshot_id`) used to validate booking requests within a configurable freshness window (`SEATMAP_SNAPSHOT_MAX_AGE_SECONDS`). | Ensures every submitted booking request is cryptographically and relationally tied to an actual server-retrieved CGV seat grid rather than unverified client claims. |
| **ADR-05** | **Pricing Model — Fixed VND Delta & Single Global Version** | Calculate per-seat selling price strictly as:<br>`owner_selling_price_vnd = cgv_original_price_vnd + configured_delta_vnd`<br>with separate configurable deltas for `Standard`, `VIP`, and `Sweet Box` (positive, zero, or negative), governed by a single centralized `pricing_rule_version` incremented atomically on any delta change. | Prohibits percentage markups and fixed replacement prices. Centralized global version prevents synchronization drift between frontend display and backend validation. Keeps original, delta, and selling prices immutable in snapshots. |
| **ADR-06** | **U22 Policy — Always Use Adult Original Price** | Use CGV's `real_price` as the sole original adult price baseline (`cgv_original_price_vnd`). Do not display `price_u22` or offer a U22 toggle to customers in MVP. | Prevents eligibility disputes and pricing confusion on the public UI while allowing the owner to manually adjust `final_confirmed_total_vnd` during customer confirmation. |
| **ADR-07** | **Sweet Box Pricing — Per-Seat Calculation & Atomic Pair Validation** | Use `real_price` (`151,000 VND`) as each Sweet Box seat's `cgv_original_price_vnd`, apply the per-seat Sweet Box delta (`configured_delta_vnd`) to each seat individually, and sum both seats for the pair total. Enforce complete `couple_code` pairing in both frontend and backend. | Prevents the double-charging bug caused by multiplying the combined pair `price` (`302,000 VND`) by 2, and prevents orphaned half-couple seat requests. |
| **ADR-08** | **Overlapping Customer Requests — Warn, Do Not Block** | If a seat is part of an active local booking request (`NEW`, `CONTACTING`, `CONFIRMED`, `BOOKING_IN_PROGRESS`) while CGV still reports it as `AVAILABLE`, keep the seat selectable, expose `cgv_status = "AVAILABLE"` and `local_request_status = "PENDING_REQUEST"`, display the warning `"Đang có yêu cầu khác cho ghế này"`, and record an overlap audit trail. | Reflects the true concierge model: a local request is not a CGV hold. Blocking seats locally would enable denial-of-inventory abuse by anonymous visitors. |
| **ADR-09** | **No Public Request Lookup & Idempotent Snapshot-Validated Submission** | Remove `GET /api/v1/public/booking-requests/{request_code}`. Require `seatmap_snapshot_id`, global `pricing_rule_version`, and `idempotency_key` on `POST /api/v1/public/booking-requests`, verifying price synchronization and ignoring any frontend-supplied prices. | A reference code plus last 4 phone digits is weak authentication for exposing customer PII. Post-submission tracking and management occur exclusively through the Admin Dashboard and direct owner contact. |
| **ADR-10** | **Admin Cookie Auth with Defense-in-Depth CSRF Protection** | Protect all state-changing Admin API routes (`POST`, `PUT`, `PATCH`, `DELETE`) with an explicit CSRF token (`X-CSRF-Token` double-submit / synchronizer check) plus `Origin`/`Referer` validation and strict CORS allowlisting alongside `HttpOnly; Secure; SameSite=Lax` JWT cookies. | `SameSite=Lax` and CORS alone are insufficient defense against cross-site request forgery across all deployment topologies. |

---

## 4. Technology Stack Evaluation

| Layer | Technology | Justification & Suitability | Simpler Alternatives Considered | Risks & Trade-offs |
|---|---|---|---|---|
| **Customer & Admin Frontend** | **React 18 + TypeScript + Vite** | Strict TypeScript contracts prevent pricing, couple-pairing, and dual-status rendering bugs; Vite delivers fast HMR and optimized production bundles. | Vanilla JS / Server-rendered templates (Rejected: difficult to synchronize complex 3D canvas camera/selection state with live dual-price drawers). | Requires strict synchronization between FastAPI OpenAPI schemas and TypeScript types. |
| **3D Visualization Engine** | **Three.js + React Three Fiber (R3F) + `@react-three/drei`** | Declarative React graph over Three.js; `InstancedMesh` renders 150–300 auditorium seats at 60 FPS with built-in raycasting (`onClick`, `onPointerOver`) and smooth POV camera transitions. | 2D SVG Seat Map (Kept as a lightweight accessibility fallback, but 3D auditorium spatial inspection is the core product differentiator). | Three.js adds ~150 KB gzipped; mitigated via route-level `React.lazy()` code splitting so 3D assets load only on the seat-map screen. |
| **Application Backend** | **Python 3.13 + FastAPI + Pydantic v2** | Matches `cgv_mcp`'s exact runtime (`requires-python >= 3.13`, `pydantic >= 2.10.6`, `httpx >= 0.27.2`), enabling zero-copy model reuse and strict request/response validation. | Flask / Django (Rejected: FastAPI provides native async concurrency, automatic OpenAPI generation, and first-class Pydantic v2 integration). | Requires dedicated async adapter to overcome synchronous `httpx` limitations in `cgv_mcp.server`. |
| **Database & ORM** | **PostgreSQL 16 + SQLAlchemy 2.0 + Alembic** | ACID transactions and unique constraints guarantee idempotent booking creation and immutable snapshot persistence; `JSONB` stores normalized seat-map grids efficiently. | SQLite (Suitable for local unit testing, but PostgreSQL is required in production for transactional concurrency, `JSONB` indexing, and managed backups). | Requires managed PostgreSQL hosting (e.g., Neon, Supabase, or container volume with automated `pg_dump`). |

---

## 5. Module Responsibilities & CGV Adapter Strategy

### 5.1 Proposed Monorepo Project Structure

```text
cgv-mcp/
├── docs/
│   └── SPRINT_0_SYSTEM_ARCHITECTURE.md # (This document)
├── src/
│   ├── cgv_mcp/                        # Existing package (reused by backend services)
│   │   ├── __init__.py
│   │   ├── models.py
│   │   └── server.py
│   └── backend/                        # FastAPI Application Backend (To be implemented in Sprint 1)
│       ├── main.py                     # FastAPI app, lifespan, strict CORS, payload size limits
│       ├── config.py                   # Validated environment configuration
│       ├── database.py                 # SQLAlchemy 2.0 engine & transactional session factory
│       ├── security/
│       │   ├── admin_auth.py           # Argon2id password verification & HttpOnly JWT cookies
│       │   ├── csrf.py                 # Double-submit CSRF token & Origin/Referer validation
│       │   └── rate_limit.py           # IP rate limiting & abuse protection middleware
│       ├── api/
│       │   ├── public.py               # Public endpoints (config, movies, cinemas, showtimes, seatmap, booking submission)
│       │   └── admin.py                # Admin endpoints (login, logout, csrf, overview, requests, recheck, pricing, retention)
│       ├── services/
│       │   ├── cgv_session_manager.py  # In-memory-only owner CGV session & asyncio.Lock() re-login
│       │   ├── cgv_adapter.py          # Async HTTP client, real deadlines, bounded retries, date conversion
│       │   ├── normalizer.py           # 3D grid normalization, Empty/Sold mapping, Sweet Box real_price extraction
│       │   ├── pricing_service.py      # Fixed VND delta pricing calculator & rule versioning
│       │   ├── snapshot_service.py     # Short-lived TTL cache + persisted SeatMapSnapshot management
│       │   ├── booking_service.py      # Snapshot validation, idempotency check, overlap audit, state machine
│       │   └── retention_service.py    # Scheduled PII anonymization for expired terminal booking requests
│       ├── models/                     # SQLAlchemy 2.0 ORM entities
│       └── schemas/                    # Strict Pydantic v2 API request/response contracts
└── frontend/                           # React + TypeScript + Vite SPA (To be implemented in Sprint 2)
    └── src/
        ├── pages/
        │   ├── public/                 # MovieCatalogPage, ShowtimePage, SeatBooking3DPage, SubmissionReceiptModal
        │   └── admin/                  # AdminLoginPage, DashboardOverview, BookingList, BookingDetail, PricingConfig
        ├── components/
        │   ├── auditorium3d/           # AuditoriumCanvas, SeatInstances, OverlapWarningBadge, CameraPOVController
        │   └── booking/                # DualPriceLegend, SelectedSeatsDrawer, NonReservationBanner, RequestForm
        └── services/                   # Typed API client (includes X-CSRF-Token & Idempotency-Key support)
```

### 5.2 Detailed Layer Responsibilities & Technical Architecture

#### A. Customer Frontend (`frontend/`)
- **Movie, Cinema & Showtime Discovery:** Displays movies, cinemas, and showtimes with format badges and aggregate remaining seat counts.
- **3D Seat-Map Visualization & Dual-Status Display:**
  - Renders the 2D grid (`SeatRow.seats`) as a 3D stepped auditorium while preserving placeholder slots (`is_placeholder: true`) as physical aisles.
  - Independently renders **CGV Status** (`cgv_status: "AVAILABLE" | "SOLD" | "UNKNOWN"`) and **Local Request Status** (`local_request_status: "NONE" | "PENDING_REQUEST"`).
  - If a seat has `cgv_status == "AVAILABLE"` and `local_request_status == "PENDING_REQUEST"`, the seat **remains selectable** and displays a distinct visual badge/tooltip: `"Đang có yêu cầu khác cho ghế này"` ("Another request is currently pending for this seat — still selectable, subject to owner confirmation").
- **Sweet Box Atomic Pair Selection & Delta Pricing Display:**
  - Clicking either seat in a `couple_code` pair automatically selects or deselects both seats together.
  - Displays the **Original Adult CGV Price** (`cgv_original_price_vnd`) and **Owner Selling Price** (`owner_selling_price_vnd`) side-by-side per seat and in the total summary drawer, along with the applied delta (`applied_delta_vnd`). Never displays `price_u22`.
  - Displays the seat map's `retrieved_at` timestamp, `seatmap_snapshot_id`, `pricing_rule_version`, and a prominent non-reservation disclaimer.
- **Idempotent Booking Request Submission:**
  - Generates a UUID v4 `idempotency_key` when the user opens the submission form.
  - Submits `{showtime_id, seatmap_snapshot_id, pricing_rule_version, requested_seat_codes, customer_name, customer_phone, customer_contact_channel, customer_note, idempotency_key}` to `POST /api/v1/public/booking-requests`.
  - Renders the immediate confirmation receipt showing `request_code`, the server-calculated price snapshot, the non-reservation warning, and the owner's contact channels. Does **not** provide a public lookup page for historical requests.

#### B. Application Backend (`src/backend/`)
- **Public REST API (`/api/v1/public/*`):** Serves sanitized catalog, schedule, and normalized 3D seat-map snapshots, and processes idempotent, snapshot-validated booking request submissions.
- **Protected Admin REST API (`/api/v1/admin/*`):** Enforces JWT cookie authentication, CSRF token verification (`X-CSRF-Token`), `Origin`/`Referer` checks, live CGV seat rechecks, status transitions, delta pricing rule updates, and PII retention tasks.

#### C. CGV Integration Layer (`src/backend/services/cgv_*.py`) & Adapter Strategy

##### 1. Adapter Implementation Decision: Dedicated Asynchronous HTTP Transport
In `src/cgv_mcp/server.py`, the existing functions (`get_cinema_list`, `get_movie_list`, etc.) call module-level synchronous functions `httpx.get()` and `httpx.post()`. They do not take a client parameter and do not configure explicit timeout arguments.

**Selected Architecture:**
To avoid breaking the standalone MCP server tools in `src/cgv_mcp/server.py` while providing the FastAPI backend with true asynchronous connection pooling, socket timeouts, and deadline management, the backend will implement **`CGVAdapter`** in `src/backend/services/cgv_adapter.py`:
- `CGVAdapter` manages a shared `httpx.AsyncClient` with pooled persistent TCP/TLS connections (`httpx.Limits(max_connections=20, max_keepalive_connections=10, keepalive_expiry=30.0)`).
- `CGVAdapter` calls CGV's HTTP endpoints directly using asynchronous I/O (`await client.get(...)`, `await client.post(...)`), directly importing and reusing:
  - `generate_signature` from `cgv_mcp.server`.
  - Constants `BASE_API_URL`, `USER_AGENT`, `X_DEVICE` from `cgv_mcp.server`.
  - All Pydantic response models (`CinemaListResponse`, `MovieListResponse`, `MovieScheduleResponse`, `CinemaScheduleResponse`, `LoginResponse`, `SeatMapResponse`) from `cgv_mcp.models`.
- This ensures that `src/cgv_mcp/server.py` remains 100% backward compatible for MCP CLI usage, while the FastAPI production service operates with genuine asynchronous, non-blocking HTTP networking.

##### 2. Real HTTP Socket Timeouts vs. Per-Attempt Network Deadline
In `httpx`, setting `httpx.Timeout(connect=5.0, read=10.0, write=5.0, pool=5.0)` configures individual socket-phase limits:
- `connect=5.0s`: Maximum time allowed to establish the TCP/TLS socket connection.
- `read=10.0s`: Maximum time allowed between receiving successive chunks of data from CGV's server.
- `write=5.0s`: Maximum time allowed to upload request payload chunks.
- `pool=5.0s`: Maximum time allowed to acquire an available connection from the connection pool.

*Critical Distinction:* Socket-phase timeouts do **not** enforce a total ceiling on the entire HTTP transaction. A slow connection could consume 4.5s connecting, 4.5s writing, and 9.5s reading successive chunks, totaling 18.5 seconds.

*Enforcement Mechanism:* To provide a true, bounded guarantee, `CGVAdapter` wraps **each individual HTTP network attempt** in an explicit **15.0-second attempt deadline** using Python's native asynchronous timeout:
```python
async with asyncio.timeout(15.0):  # Hard 15-second per-attempt network deadline
    response = await client.get(url, headers=headers, timeout=httpx_phase_timeouts)
```
If an individual network attempt (including DNS, connect, write, and complete read) exceeds 15.0 seconds, `TimeoutError` is raised immediately, terminating the socket call.

*Cumulative Operation Duration Across Retries:*
Retry backoffs occur between attempts and are **not** part of an individual HTTP network attempt. Because the adapter executes at most 1 initial attempt + 2 retries (up to 3 total attempts) with jittered backoffs ($0.5\text{s} \pm 0.1\text{s}$ and $1.5\text{s} \pm 0.2\text{s}$), the cumulative worst-case upstream latency before terminal failure is bounded to:
$$\text{Max Upstream Duration} = (3 \times 15.0\text{s}) + 0.6\text{s} + 1.7\text{s} \approx 47.3\text{ seconds}$$
The architecture explicitly limits each HTTP attempt to 15.0 seconds, and does not falsely claim that the complete multi-attempt logical operation is constrained to 15 seconds.

##### 3. Standardized Bounded Retry Policy
To eliminate ambiguity across modules, the retry policy is strictly defined as follows:
- **Baseline Sequence:** Exactly **1 initial attempt**, plus a maximum of **2 retries** (resulting in at most **3 total attempts** before failing).
- **Backoff Strategy:** Jittered exponential backoff between attempts:
  - After attempt 1 failure: wait $0.5\text{s} \pm 0.1\text{s}$.
  - After attempt 2 failure: wait $1.5\text{s} \pm 0.2\text{s}$.
- **Retryable Errors:** Only transient network and upstream server errors (`httpx.ConnectTimeout`, `httpx.ReadTimeout`, `httpx.ConnectError`, HTTP `502 Bad Gateway`, HTTP `503 Service Unavailable`, HTTP `504 Gateway Timeout`) on **idempotent read operations** (`get_cinema_list`, `get_movie_list`, `get_movie_schedules`, `get_cinema_schedules`, `get_seatmap`).
- **Non-Retryable Errors:** Client errors (HTTP `400`, `404`, `422`), Cloudflare bot-challenge HTML pages, and non-idempotent operations (such as `login`) are **never retried** on network failure.
- **Session Auth-Expiration Re-Login Exception:** If `get_seatmap` returns a confirmed authentication-expiration error in `SeatMapResponse.errors` (or HTTP `401`/`403`), `CGVSessionManager` triggers **at most 1 in-memory re-login attempt** under an `asyncio.Lock()`, followed by **at most 1 retry** of `get_seatmap` using the newly issued `u_token`.

##### 4. In-Memory-Only Owner Session Manager (`CGVSessionManager`)
- Reads `CGV_EMAIL` and `CGV_PASSWORD` from server environment variables.
- Stores the active `u_token` (`access_token`), `customer_id` (`entity_id`), and `authenticated_at` timestamp **strictly in private process memory** (never written to PostgreSQL, disk files, or logs).
- Uses an `asyncio.Lock()` around `login()` so concurrent cache misses when the session is uninitialized or expired trigger only a single upstream login call.
- Assumes a **single backend instance/worker process** (`uvicorn --workers 1`) in MVP. If horizontal scaling is required in the future, a dedicated encrypted in-memory session coordinator must be designed rather than falling back to database token persistence.

---

## 6. API Boundary Design

All endpoints are prefixed with `/api/v1`. Every request and response is validated with strict Pydantic v2 models (`extra="forbid"` on request bodies; `extra="ignore"` on responses).

### 6.1 Public Customer REST API

> **Security Note — Removal of Public Booking Lookup:** The previously considered `GET /api/v1/public/booking-requests/{request_code}` endpoint has been **permanently removed** (ADR-09). A reference code combined with `phone_last4` does not provide adequate authentication to protect customer PII against enumeration. Customers receive their complete receipt and reference code immediately upon submission, and all subsequent status inquiries are handled directly with the project owner via the contact channels displayed on the receipt.

| Method & Path | Purpose | Query / Body Parameters | Key Response Fields |
|---|---|---|---|
| `GET /api/v1/public/config` | Retrieve owner support contact info & disclaimers | None | `support_name`, `support_phone`, `zalo_contact`, `working_hours`, `disclaimer_text` |
| `GET /api/v1/public/movies` | List currently showing movies | None | `retrieved_at`, `movies: [{id, sku, name, thumbnail, trailer_url, rating_code, duration_minutes, release_date, is_sneakshow}]` |
| `GET /api/v1/public/cinemas` | List all CGV cinemas grouped by city | None | `retrieved_at`, `cities: [{city_name, cinemas: [{id, code, name, address, latitude, longitude, specials}]}]` |
| `GET /api/v1/public/showtimes` | Get showtimes by movie SKU or cinema ID | `date: YYYY-MM-DD`, `movie_sku: Optional[str]`, `cinema_id: Optional[str]` | `retrieved_at`, `date`, `schedules: [{cinema_id, cinema_name, movie_sku, movie_name, format_name, cinema_type, sessions: [{showtime_id, time, end_time, room_name, remaining_seats, is_booking}]}]` |
| `GET /api/v1/public/showtimes/{showtime_id}/seatmap` | Get normalized 3D seat map, `seatmap_snapshot_id`, dual statuses & delta prices | `cinema_id: str`, `date: YYYY-MM-DD` | `seatmap_snapshot_id`, `retrieved_at`, `pricing_calculated_at`, `expires_for_submission_at`, `cache_age_seconds`, `disclaimer`, `showtime_id`, `cinema_id`, `pricing_rule_version`, `category_deltas: {STANDARD, VIP, SWEET_BOX}`, `grid: {total_rows, max_cols, rows: [{row_label, row_index, slots: [SeatSlot]}]}`, `legend: [CategoryPricing]` |
| `POST /api/v1/public/booking-requests` | Submit an idempotent, snapshot-validated customer booking request | Header: `Idempotency-Key: <UUIDv4>`<br>Body: `{showtime_id, seatmap_snapshot_id, pricing_rule_version, requested_seat_codes: ["L8","L7"], customer_name, customer_phone, customer_contact_channel, customer_note}` | `request_code`, `status: "NEW"`, `created_at`, `seatmap_snapshot_id`, `seatmap_retrieved_at`, `price_snapshot_created_at`, `pricing_rule_version`, `seats: [{seat_code, seat_category, couple_code, cgv_original_price_vnd, applied_delta_vnd, owner_selling_price_vnd, had_pending_overlap_warning}]`, `pricing_summary: {cgv_original_total_vnd, total_applied_delta_vnd, owner_selling_total_vnd}`, `disclaimer`, `owner_contact` |

#### Normalized `SeatSlot` Schema (Returned to 3D Frontend)

```json
{
  "slot_index": 3,
  "row_label": "L",
  "row_index": 10,
  "is_placeholder": false,
  "seat_id": "8",
  "seat_code": "L8",
  "area_number": "01200401",
  "seat_category": "SWEET_BOX",
  "seat_category_label": "Sweet Box",
  "color_hex": "#da1b68",
  "cgv_status": "AVAILABLE",
  "local_request_status": "PENDING_REQUEST",
  "local_overlap_warning": "Đang có yêu cầu khác cho ghế này",
  "is_selectable": true,
  "couple_code": "82",
  "paired_seat_code": "L7",
  "combo_size": 2,
  "cgv_original_price_vnd": 151000,
  "applied_delta_vnd": -16000,
  "owner_selling_price_vnd": 135000,
  "pricing_rule_version": 3,
  "position_3d": { "x": -4.2, "y": 2.5, "z": 5.0 }
}
```

### 6.2 Protected Admin REST API

All state-changing Admin endpoints (`POST`, `PUT`, `PATCH`, `DELETE`) require both the `HttpOnly` admin JWT cookie **and** a valid `X-CSRF-Token` header matching the CSRF token, plus `Origin`/`Referer` validation.

| Method & Path | Purpose | Request Payload / Query | Response Summary |
|---|---|---|---|
| `POST /api/v1/admin/auth/login` | Authenticate admin user | `{username, password}` | Sets `HttpOnly` JWT cookie + sets `csrf_token` cookie; returns `{admin_id, username, csrf_token}` |
| `POST /api/v1/admin/auth/logout` | Clear admin session & CSRF cookies | Header: `X-CSRF-Token` | `{status: "logged_out"}` |
| `GET /api/v1/admin/auth/csrf` | Retrieve/refresh CSRF token for active admin session | None | `{csrf_token}` |
| `GET /api/v1/admin/dashboard/overview` | Summary KPI metrics & in-memory CGV session health | None | `counts_by_status`, `today_requests`, `overlapping_active_requests`, `cgv_session_status: {in_memory_token_present, authenticated_at}` |
| `GET /api/v1/admin/booking-requests` | List & filter booking requests | `status`, `date`, `has_overlap`, `search`, `page`, `page_size` | Paginated list of booking requests with dual-price totals and overlap badges |
| `GET /api/v1/admin/booking-requests/{id}` | Full booking request detail & audit trail | None | Full request details, requested seats, immutable price snapshots, overlap audit records, status history, recheck logs |
| `POST /api/v1/admin/booking-requests/{id}/recheck` | Live availability & price recheck against CGV (bypasses cache) | Header: `X-CSRF-Token` | Calls `get_seatmap` live; creates a new `SeatMapSnapshot`; returns `{rechecked_at, recheck_snapshot_id, all_seats_available_on_cgv: bool, competing_local_requests: [...], seat_statuses: [{seat_code, submission_cgv_status, live_cgv_status, snapshot_cgv_price_vnd, live_cgv_price_vnd}]}` |
| `PATCH /api/v1/admin/booking-requests/{id}/status` | Transition booking request status | Header: `X-CSRF-Token`<br>Body: `{new_status, final_confirmed_total_vnd: Optional[int], cgv_order_reference: Optional[str], admin_note: str}` | Updated booking request + newly appended `BookingStatusHistory` entry |
| `PATCH /api/v1/admin/booking-requests/{id}/price` | Post-confirmation manual price adjustment | Header: `X-CSRF-Token`<br>Body: `{new_confirmed_total_vnd: int, reason_note: str}` | Updates `final_confirmed_total_vnd` and appends an audit entry in `BookingStatusHistory` |
| `GET /api/v1/admin/pricing-rules` | List fixed VND delta pricing rules by seat category | None | Active `global_pricing_rule_version` and category rules for `STANDARD`, `VIP`, `SWEET_BOX` with `configured_delta_vnd`, `applied_global_version`, and `updated_at` |
| `PUT /api/v1/admin/pricing-rules/{seat_category}` | Update fixed VND delta for a seat category | Header: `X-CSRF-Token`<br>Body: `{configured_delta_vnd: int, reason_note: str}` | Atomically increments `global_pricing_rule_version`, updates `configured_delta_vnd` and `applied_global_version` for `seat_category`, and returns updated rules (never alters historical booking request snapshots) |
| `PUT /api/v1/admin/system-config` | Update owner contact info, freshness thresholds & PII retention settings | Header: `X-CSRF-Token`<br>Body: `{support_phone, zalo_contact, disclaimer_text, seatmap_cache_ttl_seconds, snapshot_max_age_seconds, pii_retention_days}` | Updated `SystemConfig` |
| `POST /api/v1/admin/maintenance/run-pii-retention` | Execute PII anonymization for expired terminal requests | Header: `X-CSRF-Token` | `{anonymized_requests_count, executed_at}` |

---

## 7. Database Entity Design & Snapshot Architecture

### 7.1 Short-Lived Cache vs. Persisted Seat-Map Snapshots

A central architectural requirement is the strict separation between **ephemeral upstream caching** and **persisted server-side seat-map snapshots**:

1. **In-Memory Upstream Cache (Traffic Shield):**
   - **Movies & Cinemas Cache:** TTL **30 minutes**.
   - **Showtimes Cache:** TTL **5 minutes**.
   - **Active Seat-Map Lookup Cache:** TTL **30–45 seconds** (`SEATMAP_CACHE_TTL_SECONDS`). When multiple visitors open the same showtime within 45 seconds, the backend serves the most recent persisted `SeatMapSnapshot` (`seatmap_snapshot_id`) without issuing redundant `POST /api/ticket/seatmap` calls to CGV.
2. **Persisted `SeatMapSnapshot` (`seatmap_snapshots` table in PostgreSQL):**
   - Every time the backend fetches a seat map from CGV (on a cache miss or an admin live recheck), it normalizes the response, calculates delta pricing using active rules, and inserts an immutable row into `seatmap_snapshots` with a unique `id` (`seatmap_snapshot_id`) and `retrieved_at` UTC timestamp. Snapshots are append-only and **never overwritten**, ensuring complete auditability.
   - Each snapshot stores:
     - `id` (`seatmap_snapshot_id`, UUID)
     - `showtime_id` (`session_id`), `cinema_id`, `show_date`
     - `retrieved_at` (exact UTC timestamp when CGV responded)
     - `pricing_calculated_at` (exact UTC timestamp when pricing was computed)
     - `pricing_rule_version` (active global pricing rule version at snapshot capture)
     - `category_deltas_json` (snapshot of active category deltas: `{"STANDARD": delta_std, "VIP": delta_vip, "SWEET_BOX": delta_swb}`)
     - `source_type` (`PUBLIC_CACHE_MISS` | `ADMIN_LIVE_RECHECK`)
     - `normalized_grid_json`: Structured seat grid cleanly separating raw CGV data from calculated display pricing for every slot:
       - **Raw CGV Seat Data:** `slot_index`, `row_label`, `row_index`, `is_placeholder`, `seat_id`, `seat_code`, `area_number`, `cgv_status` (`AVAILABLE` | `SOLD` | `UNKNOWN`), `cgv_original_price_vnd` (adult `real_price`), `seat_category`, `couple_code`, `combo_size`.
       - **Calculated Display Pricing at Snapshot Time:** `applied_delta_vnd`, `owner_selling_price_vnd`.
     - *Historical Reproduction Guarantee:* Because `normalized_grid_json` and `category_deltas_json` preserve both the raw adult baseline price and the applied delta at retrieval time, any snapshot can faithfully reproduce the exact pricing presented to the customer when the seat map was loaded. If pricing rules subsequently change, the backend compares the historical prices stored in the snapshot with the current active rules to generate the HTTP 409 `PRICING_RULE_VERSION_MISMATCH` comparison payload.
   - **Configurable Submission Freshness Threshold (`SEATMAP_SNAPSHOT_MAX_AGE_SECONDS`):**
     - Default: **300 seconds (5 minutes)** (configurable in `system_configs`).
     - When a customer submits `POST /api/v1/public/booking-requests` referencing `seatmap_snapshot_id`, the backend verifies that `now() - snapshot.retrieved_at <= SEATMAP_SNAPSHOT_MAX_AGE_SECONDS`. If the snapshot is older than the threshold, the backend rejects the submission with HTTP `409 Conflict` (`SEATMAP_SNAPSHOT_EXPIRED`) and prompts the frontend to refresh the seat map.
   - **Snapshot Retention:** Snapshots referenced by any `BookingRequest` (`submission_snapshot_id` or `latest_recheck_snapshot_id`) are marked `is_pinned_by_booking = True` and retained permanently as historical evidence. Unpinned snapshots older than 24 hours are purged by a periodic cleanup job.
3. **Zero Database Persistence of CGV Credentials or Tokens:**
   - Active CGV `u_token` (`access_token`) and `customer_id` (`entity_id`) are **never** stored in PostgreSQL. They reside strictly in backend process memory (`CGVSessionManager`).

### 7.2 Entity-Relationship Diagram

```mermaid
erDiagram
    ADMIN_USERS ||--o{ BOOKING_STATUS_HISTORY : "records"
    ADMIN_USERS ||--o{ PRICING_RULES : "updates"
    CINEMAS ||--o{ SHOWTIMES : "hosts"
    MOVIES ||--o{ SHOWTIMES : "screened_at"
    SHOWTIMES ||--o{ SEATMAP_SNAPSHOTS : "captures"
    SHOWTIMES ||--o{ BOOKING_REQUESTS : "requested_for"
    SEATMAP_SNAPSHOTS ||--o{ BOOKING_REQUESTS : "submission_snapshot"
    BOOKING_REQUESTS ||--|{ REQUESTED_SEATS : "contains"
    BOOKING_REQUESTS ||--|{ BOOKING_STATUS_HISTORY : "tracks"

    MOVIES {
        varchar sku PK "CGV Movie SKU (e.g. 26028100)"
        varchar cgv_movie_id "CGV MovieItem.id"
        varchar name "Movie title"
        varchar thumbnail_url "Poster URL"
        varchar trailer_url "Nullable trailer URL"
        varchar rating_code "e.g. T13, T16, T18, P"
        int duration_minutes "movie_endtime"
        varchar release_date "Release date string"
        boolean is_sneakshow "Sneak show flag"
        timestamptz last_synced_at "Last sync from CGV"
    }

    CINEMAS {
        varchar id PK "CGV Cinema ID (e.g. 006)"
        varchar code "Cinema code"
        varchar name "e.g. CGV CT Plaza"
        varchar city_name "City group name"
        text address "Physical address"
        varchar latitude "Latitude"
        varchar longitude "Longitude"
        jsonb specials_json "Special auditoriums list"
        timestamptz last_synced_at "Last sync from CGV"
    }

    SHOWTIMES {
        bigint showtime_id PK "CGV Session.id (e.g. 15383134)"
        varchar cinema_id FK "References CINEMAS.id"
        varchar movie_sku FK "References MOVIES.sku"
        date show_date "Normalized YYYY-MM-DD"
        varchar show_time "HH:MM (e.g. 22:00)"
        varchar end_time "cinox_endtime"
        varchar room_name "Auditorium name (e.g. Cinema 1)"
        varchar format_name "Language/format (e.g. 2D Vietnam Sub)"
        varchar showing_type "showing_type code"
        int remaining_seats "Aggregate remaining seats"
        boolean is_booking "Booking enabled flag"
        timestamptz last_synced_at "Last sync timestamp"
    }

    SEATMAP_SNAPSHOTS {
        uuid id PK "seatmap_snapshot_id (UUID)"
        bigint showtime_id FK "References SHOWTIMES.showtime_id"
        varchar cinema_id "CGV Cinema ID"
        date show_date "Show date"
        varchar source_type "PUBLIC_CACHE_MISS | ADMIN_LIVE_RECHECK"
        int pricing_rule_version "Global pricing_rule_version active at snapshot creation"
        jsonb category_deltas_json "Snapshot of active category deltas {STANDARD, VIP, SWEET_BOX}"
        jsonb normalized_grid_json "Structured grid: raw CGV data distinct from calculated display pricing"
        int available_count "Count of AVAILABLE seats"
        int sold_count "Count of SOLD seats"
        int unknown_count "Count of UNKNOWN seats"
        int upstream_latency_ms "Diagnostic latency without credentials"
        timestamptz retrieved_at "Exact UTC time fetched from CGV"
        timestamptz pricing_calculated_at "UTC timestamp when pricing was applied"
        boolean is_pinned_by_booking "True if linked to a booking request"
    }

    PRICING_RULES {
        serial id PK "Rule ID"
        varchar seat_category UK "STANDARD | VIP | SWEET_BOX"
        int configured_delta_vnd "Signed VND delta (+, 0, or -)"
        int applied_global_version "Global pricing_rule_version when this rule was last updated"
        text description "Rule description / change reason"
        int updated_by_admin_id FK "References ADMIN_USERS.id"
        timestamptz updated_at "Last modified timestamp"
    }

    BOOKING_REQUESTS {
        uuid id PK "Internal UUID"
        varchar request_code UK "Human reference (e.g. CGV3D-20261122-8F4A)"
        varchar idempotency_key UK "Client UUIDv4 idempotency key"
        varchar request_payload_hash "SHA-256 hash of canonical submission payload"
        bigint showtime_id FK "References SHOWTIMES.showtime_id"
        uuid submission_snapshot_id FK "References SEATMAP_SNAPSHOTS.id"
        uuid latest_recheck_snapshot_id "Nullable latest admin recheck snapshot UUID"
        int submitted_pricing_rule_version "Global pricing_rule_version verified during submission"
        varchar customer_name "Customer name (Nullified/Redacted after PII retention expiry)"
        varchar customer_phone "Customer phone (Nullified/Redacted after PII retention expiry)"
        varchar customer_contact_channel "ZALO | PHONE | SMS"
        text customer_note "Optional note (Nullified after PII retention expiry)"
        boolean is_pii_anonymized "True once retention policy redacts PII"
        timestamptz pii_anonymized_at "Nullable timestamp of PII redaction"
        varchar status "NEW | CONTACTING | CONFIRMED | BOOKING_IN_PROGRESS | COMPLETED | REJECTED | CANCELLED"
        int cgv_original_total_vnd "Immutable sum of per-seat cgv_original_price_vnd"
        int total_applied_delta_vnd "Immutable sum of per-seat applied_delta_vnd"
        int owner_selling_total_vnd "Immutable sum of per-seat owner_selling_price_vnd"
        int final_confirmed_total_vnd "Nullable final price manually confirmed by owner"
        timestamptz price_snapshot_created_at "UTC timestamp of immutable price calculation"
        boolean had_overlap_at_submission "True if any seat had PENDING_REQUEST at submission"
        jsonb overlapping_request_codes_json "Audit list of competing active request_codes at submission"
        varchar cgv_order_reference "Nullable owner CGV booking code after manual purchase"
        text admin_internal_note "Owner internal working notes"
        timestamptz seatmap_retrieved_at "retrieved_at of submission_snapshot_id"
        timestamptz last_rechecked_at "Timestamp of last admin live recheck"
        timestamptz created_at "Submission timestamp"
        timestamptz updated_at "Last status update timestamp"
    }

    REQUESTED_SEATS {
        serial id PK "Row ID"
        uuid booking_request_id FK "References BOOKING_REQUESTS.id"
        varchar seat_id "CGV Seat.id (e.g. 8)"
        varchar seat_code "Row+ID (e.g. L8)"
        varchar row_label "Row label (e.g. L)"
        int grid_col_index "0-based slot index"
        varchar area_number "CGV areanumber (e.g. 01200401)"
        varchar seat_category "STANDARD | VIP | SWEET_BOX"
        varchar couple_code "Nullable pair code (e.g. 82)"
        int cgv_original_price_vnd "Immutable CGV adult real_price per seat"
        int applied_delta_vnd "Immutable configured_delta_vnd applied to this seat"
        int owner_selling_price_vnd "Immutable cgv_original_price_vnd + applied_delta_vnd"
        int pricing_rule_version "Immutable global pricing_rule_version applied to this seat"
        varchar cgv_status_at_submission "AVAILABLE"
        varchar local_status_at_submission "NONE | PENDING_REQUEST"
        varchar cgv_status_at_last_recheck "Nullable: AVAILABLE | SOLD | UNKNOWN"
    }

    ADMIN_USERS {
        serial id PK "Admin ID"
        varchar username UK "Admin login username"
        varchar password_hash "Argon2id password hash"
        boolean is_active "Account enabled"
        timestamptz last_login_at "Last login timestamp"
        timestamptz created_at "Created timestamp"
    }

    BOOKING_STATUS_HISTORY {
        serial id PK "History entry ID"
        uuid booking_request_id FK "References BOOKING_REQUESTS.id"
        varchar from_status "Nullable previous status"
        varchar to_status "New status"
        int changed_by_admin_id FK "Nullable admin user ID (null on initial customer creation)"
        int from_confirmed_total_vnd "Nullable previous confirmed total"
        int to_confirmed_total_vnd "Nullable new confirmed total"
        jsonb recheck_summary_json "Optional live seat recheck comparison & overlap audit"
        text note "Reason or audit note (Mandatory on price adjustment or rejection)"
        timestamptz created_at "Transition timestamp"
    }

    SYSTEM_CONFIGS {
        varchar config_key PK "e.g. pricing_rule_version, snapshot_max_age_seconds, pii_retention_days"
        text config_value "Central global version integer or configuration JSON/string"
        timestamptz updated_at "Last updated"
    }
```

---

## 8. Core Business Logic, Pricing Synchronization & Validation Rules

### 8.1 Dual-Status Seat Availability & Overlapping Request Handling (ADR-08)

1. **Authoritative CGV Status (`cgv_status`):**
   - `seat.id is None` $\rightarrow$ `is_placeholder = True`, `is_selectable = False`.
   - `seat.status == "Empty"` $\rightarrow$ `cgv_status = "AVAILABLE"`, `is_selectable = True`.
   - `seat.status == "Sold"` $\rightarrow$ `cgv_status = "SOLD"`, `is_selectable = False`.
   - Any other or missing value $\rightarrow$ `cgv_status = "UNKNOWN"`, `is_selectable = False`.
2. **Independent Local Request Status (`local_request_status`):**
   - A seat's `local_request_status` is dynamically computed by querying `requested_seats` joined with `booking_requests` for the same `showtime_id` where `booking_requests.status IN ('NEW', 'CONTACTING', 'CONFIRMED', 'BOOKING_IN_PROGRESS')`.
   - Terminal statuses (`COMPLETED`, `REJECTED`, `CANCELLED`) do **not** count as active local pending requests.
   - If one or more active local requests exist for a seat:
     - `local_request_status = "PENDING_REQUEST"`
     - `local_overlap_warning = "Đang có yêu cầu khác cho ghế này"`
   - Otherwise:
     - `local_request_status = "NONE"`
     - `local_overlap_warning = null`
3. **Non-Blocking Selection & Audit Trail:**
   - `local_request_status == "PENDING_REQUEST"` **never** alters `cgv_status` and **never** sets `is_selectable = False` when `cgv_status == "AVAILABLE"`.
   - When a customer submits a request that includes any seat currently in `PENDING_REQUEST` state, the backend records `had_overlap_at_submission = True` and saves the competing active `request_code` values in `overlapping_request_codes_json` on `booking_requests` (and `local_status_at_submission = "PENDING_REQUEST"` on `requested_seats`), providing the project owner with a complete conflict audit trail in the Admin Dashboard.

### 8.2 Delta Pricing, Sweet Box Pairing & Price Synchronization (ADRs 05, 06, 07)

1. **Original Adult Per-Seat Price (`cgv_original_price_vnd`):**
   - Sourced strictly from `Seat.real_price` (adult price baseline). `Seat.price_u22` is ignored in MVP.
   - For `Sweet Box` seats in `seatmap_result.json` (`price = 302000`, `real_price = 151000`, `combo = 2`), each individual seat has `cgv_original_price_vnd = 151000`.
2. **Per-Seat Owner Selling Price (`owner_selling_price_vnd`):**
   - For each seat's normalized category (`STANDARD`, `VIP`, `SWEET_BOX`), look up the active category rule (`configured_delta_vnd`, `applied_global_version`) under the single centralized `global_pricing_rule_version`:
     $$\text{owner\_selling\_price\_vnd} = \text{cgv\_original\_price\_vnd} + \text{configured\_delta\_vnd}$$
3. **Sweet Box Pair Totals & Atomic Pair Validation:**
   - Both individual seats in a `couple_code` pair are stored as separate rows in `requested_seats`.
   - The pair total is the sum of the two individual seats ($151,000 + 151,000 = 302,000\text{ VND}$ original, plus $2 \times \Delta_{\text{SweetBox}}$).
   - The combined pair `Seat.price` (`302,000 VND`) is **never** multiplied by 2.
4. **Single Global Pricing Version & Historical Price Reproduction:**
   - **Single Global Pricing Version:** A single global integer `pricing_rule_version` is maintained centrally in `system_configs` and incremented atomically inside an ACID transaction whenever any category delta changes. Individual `pricing_rules` rows record `applied_global_version` reflecting the global version when updated; they do not maintain separate diverging version counters.
   - **Snapshot Pricing Guarantee:** Every seat-map retrieval (`GET /api/v1/public/showtimes/{showtime_id}/seatmap`) computes display prices under the active `global_pricing_rule_version`, saves `pricing_rule_version`, `category_deltas_json`, and calculated selling prices within `SeatMapSnapshot`, and returns the global version to the customer frontend.
   - **Submission Validation:** When submitting `POST /api/v1/public/booking-requests`, the customer frontend sends `pricing_rule_version` (the global version previously displayed to the customer).
   - **Backend Price Protection & Historical Comparison:**
     - The backend checks `submitted_pricing_rule_version` against the current active `global_pricing_rule_version`.
     - The backend loads the referenced `SeatMapSnapshot` by `seatmap_snapshot_id`.
     - Because `SeatMapSnapshot` stores `pricing_rule_version`, `category_deltas_json`, and both raw adult baseline prices and calculated display prices in `normalized_grid_json`, it fully reproduces the historical prices displayed to the customer.
     - If `submitted_pricing_rule_version != current_global_pricing_rule_version`:
       - The backend **rejects** the submission with **HTTP 409 Conflict** (`PRICING_RULE_VERSION_MISMATCH`).
       - To build the comparison payload, the backend extracts the previously displayed prices (`old_selling_price`) directly from `snapshot.normalized_grid_json` and computes the new prices (`new_selling_price = cgv_original_price_vnd + current_category_delta`) for each requested seat.
       - The response payload returns detailed comparison data:
         ```json
         {
           "error_code": "PRICING_RULE_VERSION_MISMATCH",
           "message": "Giá vé đã được cập nhật kể từ lúc bạn xem sơ đồ ghế. Vui lòng xác nhận lại giá mới.",
           "submitted_pricing_rule_version": 2,
           "current_pricing_rule_version": 3,
           "old_estimated_total_vnd": 280000,
           "new_estimated_total_vnd": 300000,
           "price_differences": [
             { "seat_code": "L8", "old_selling_price": 140000, "new_selling_price": 150000 },
             { "seat_code": "L7", "old_selling_price": 140000, "new_selling_price": 150000 }
           ]
         }
         ```
       - The frontend catches this 409 and displays a clear confirmation dialog asking the customer to confirm the new total before re-submitting with `current_pricing_rule_version`.
     - If versions match:
       - The server computes the immutable price snapshot using current active rules.
       - Stores an **immutable price snapshot** (`cgv_original_total_vnd`, `total_applied_delta_vnd`, `owner_selling_total_vnd`, `price_snapshot_created_at`) on `booking_requests` and individual seat records in `requested_seats`. Changing pricing rules later will never alter historical booking requests.

### 8.3 Idempotency & Concurrency Race Condition Handling (ADR-09)

When `POST /api/v1/public/booking-requests` is received, the backend executes the following strict pipeline:

1. **Canonical Payload Definition & Hashing:**
   The client must send an `Idempotency-Key` header (`UUIDv4`).
   The backend constructs a canonical JSON string containing all business-affecting fields:
   ```python
   canonical_dict = {
       "showtime_id": str(request.showtime_id),
       "seatmap_snapshot_id": str(request.seatmap_snapshot_id),
       "pricing_rule_version": int(request.pricing_rule_version),
       "requested_seat_codes": sorted(list(set(request.requested_seat_codes))),
       "customer_name": request.customer_name.strip(),
       "customer_phone": normalize_phone(request.customer_phone),
       "customer_contact_channel": request.customer_contact_channel,
       "customer_note": (request.customer_note or "").strip(),
   }
   payload_hash = hashlib.sha256(json.dumps(canonical_dict, sort_keys=True).encode("utf-8")).hexdigest()
   ```
2. **Handling Concurrent Duplicate Submissions & PostgreSQL Unique Constraint:**
   - The PostgreSQL database enforces a strict unique constraint: `UNIQUE (idempotency_key)` on `booking_requests`.
   - **Race Condition Scenario (Double-Click or Parallel Network Retries):**
     - If two identical requests with the same `Idempotency-Key` arrive simultaneously at the backend, both enter their respective database transactions.
     - One transaction successfully commits the `INSERT INTO booking_requests`.
     - The second transaction hits the unique constraint on `idempotency_key` and raises an `IntegrityError`.
     - The backend catches `IntegrityError`, rolls back the second transaction, queries the existing committed request by `idempotency_key`, and compares the stored `request_payload_hash` with the incoming `payload_hash`:
       - **Same Key + Same Payload Hash:** Returns the existing booking request receipt (HTTP `200 OK` or `201 Created` with header `X-Idempotent-Replay: true`). No duplicate booking request is created.
       - **Same Key + Different Payload Hash:** Rejects the request with **HTTP 409 Conflict** (`IDEMPOTENCY_KEY_PAYLOAD_MISMATCH`, "Idempotency key has already been used with a different request payload").
3. **Snapshot Freshness & Couple Seat Validation:**
   - Verifies `snapshot.showtime_id == request.showtime_id`.
   - Verifies `now_utc - snapshot.retrieved_at <= SEATMAP_SNAPSHOT_MAX_AGE_SECONDS` (default: 300s).
   - Verifies every requested seat exists in `snapshot.normalized_grid_json` and had `cgv_status == "AVAILABLE"`.
   - Verifies atomic couple seat completeness: if any seat with `couple_code == C` is requested, all seats in the snapshot sharing `couple_code == C` must be included in `requested_seat_codes`.

### 8.4 Booking Status Lifecycle & Final Price Governance

```mermaid
stateDiagram-v2
    [*] --> NEW : Customer submits idempotent request
    NEW --> CONTACTING : Admin initiates customer contact
    NEW --> REJECTED : Seats sold out on CGV / invalid request
    NEW --> CANCELLED : Customer cancels
    
    CONTACTING --> CONFIRMED : Live CGV recheck passes & customer confirms final price
    CONTACTING --> REJECTED : Seats no longer available on CGV
    CONTACTING --> CANCELLED : Customer declines or unreachable
    
    CONFIRMED --> BOOKING_IN_PROGRESS : Owner starts manual booking on personal CGV account
    CONFIRMED --> CANCELLED : Customer cancels before purchase
    
    BOOKING_IN_PROGRESS --> COMPLETED : Owner completes CGV purchase & delivers ticket code
    BOOKING_IN_PROGRESS --> REJECTED : Seat taken on CGV during manual checkout
    BOOKING_IN_PROGRESS --> CANCELLED : Cancelled prior to payment completion
    
    COMPLETED --> [*]
    REJECTED --> [*]
    CANCELLED --> [*]
```

#### Final Price Governance Rules
1. **Transition to `CONFIRMED`:**
   - **Mandatory Requirements:**
     - `final_confirmed_total_vnd` must be explicitly provided ($\ge 0$).
     - The request must have a valid live CGV recheck record (`last_rechecked_at`) performed within the preceding 15 minutes confirming all seats remain `AVAILABLE` on CGV.
     - `admin_note` recording customer confirmation.
2. **Transition to `COMPLETED`:**
   - Preserves `final_confirmed_total_vnd` exactly as confirmed. It is **never** automatically recalculated or overwritten.
   - **Mandatory:** `cgv_order_reference` (official CGV booking code) or delivery proof note.
3. **Post-Confirmation Price Adjustments:**
   - If the final price must be altered after reaching `CONFIRMED` (e.g., customer requested concession add-on or owner granted manual discount):
     - Executed via `PATCH /api/v1/admin/booking-requests/{id}/price`.
     - Mandatory inputs: `new_confirmed_total_vnd`, `reason_note`.
     - Appends an audit entry in `booking_status_history` recording `from_confirmed_total_vnd`, `to_confirmed_total_vnd`, `changed_by_admin_id`, `reason_note`, and timestamp.

---

## 9. System Sequence Diagrams

### 9.1 High-Level System Architecture Diagram

```mermaid
flowchart TB
    subgraph ClientTier["Client Tier (Browser)"]
        CustApp["Customer Web App (React + TS + Vite)"]
        R3FEngine["3D Auditorium Renderer (Three.js + R3F)"]
        AdminUI["Admin Dashboard SPA (React + TS)"]
        CustApp --- R3FEngine
    end

    subgraph BackendTier["Application Backend (Python 3.13 + FastAPI, Single-Process MVP)"]
        PublicAPI["Public REST API (/api/v1/public/*)"]
        AdminAPI["Admin REST API (/api/v1/admin/* + CSRF Guard)"]
        
        subgraph CoreServices["Domain & Application Services"]
            BookingSvc["Booking Request, Snapshot Validator & State Machine"]
            PricingSvc["Fixed VND Delta Pricing Service & Version Guard"]
            NormSvc["3D Grid, Dual-Status & Sweet Box Normalizer"]
            SnapSvc["Short-TTL Cache & Persisted SeatMapSnapshot Service"]
            RetentSvc["PII Retention & Anonymization Service"]
        end
        
        subgraph IntegrationLayer["CGV Integration Layer"]
            Adapter["CGV Adapter (httpx.AsyncClient + 15s Per-Attempt Deadline + Retries)"]
            SessionMgr["In-Memory Owner CGV Session Manager (asyncio.Lock)"]
            MCPModule["Existing cgv_mcp Package (Library: generate_signature + models.py)"]
        end
    end

    subgraph DataTier["Persistence Tier"]
        Postgres[("PostgreSQL 16 (No CGV Tokens Stored)")]
    end

    subgraph ExternalTier["External Upstream (CJ CGV Vietnam)"]
        CGVPublic["CGV Public Mobile Catalog & Schedule APIs"]
        CGVAuth["CGV Customer Login & SeatMap APIs (/api/ticket/seatmap)"]
    end

    CustApp -->|"HTTPS JSON + Idempotency-Key (No Public Lookup)"| PublicAPI
    AdminUI -->|"HTTPS JSON + HttpOnly JWT Cookie + X-CSRF-Token"| AdminAPI

    PublicAPI --> BookingSvc
    PublicAPI --> PricingSvc
    PublicAPI --> SnapSvc
    AdminAPI --> BookingSvc
    AdminAPI --> PricingSvc
    AdminAPI --> SnapSvc
    AdminAPI --> RetentSvc

    SnapSvc --> Adapter
    BookingSvc --> Postgres
    PricingSvc --> Postgres
    SnapSvc --> Postgres
    RetentSvc --> Postgres

    Adapter --> NormSvc
    Adapter --> SessionMgr
    Adapter -->|"Imports models & signature helper"| MCPModule
    SessionMgr -->|"Imports signature helper"| MCPModule
    SessionMgr -->|"Executes login via async client"| Adapter

    Adapter -->|"Async GET (15s Per-Attempt Deadline, httpx.AsyncClient)"| CGVPublic
    Adapter -->|"Async POST (In-Memory U-Token + X-Device + HMAC-SHA256)"| CGVAuth
```

### 9.2 Customer Booking Request Sequence Diagram (Snapshot-Validated, Price-Synchronized & Idempotent)

```mermaid
sequenceDiagram
    autonumber
    actor Customer as Customer (Browser)
    participant FE as React + R3F Frontend
    participant API as FastAPI Public API
    participant Svc as Booking & Pricing Service
    participant DB as PostgreSQL

    Customer->>FE: Select Sweet Box pair L8 & L7 (couple_code="82") in 3D view
    FE->>FE: Auto-link L8 + L7; show cgv_status="AVAILABLE" & local_request_status="PENDING_REQUEST" warning if applicable
    FE->>Customer: Display per-seat adult price (151k) vs Owner price (151k + delta), retrieved_at & non-reservation banner
    Customer->>FE: Enter Name, Phone, Contact Channel & click "Submit Booking Request"
    FE->>API: POST /api/v1/public/booking-requests (Header: Idempotency-Key, Body: showtime_id, seatmap_snapshot_id, pricing_rule_version, ["L8","L7"], contact)
    API->>Svc: Validate payload size, rate limits & format
    Svc->>DB: Check idempotency_key in booking_requests
    alt Idempotency Key Already Exists
        DB-->>Svc: Existing booking_request + request_payload_hash
        alt Payload Hash Matches
            Svc-->>API: Return existing receipt (HTTP 200/201, X-Idempotent-Replay: true)
        else Payload Hash Mismatch
            Svc-->>API: Abort with HTTP 409 Conflict (IDEMPOTENCY_KEY_PAYLOAD_MISMATCH)
        end
    else New Idempotency Key
        Svc->>DB: Load SeatMapSnapshot by seatmap_snapshot_id & current active PricingRules
        Svc->>Svc: Verify snapshot freshness (age <= 300s) & showtime binding
        alt Submitted Pricing Rule Version != Current Global Version
            Svc-->>API: Abort with HTTP 409 Conflict (PRICING_RULE_VERSION_MISMATCH, old_price, new_price)
            API-->>FE: HTTP 409 Conflict
            FE-->>Customer: Display price update dialog ("Giá vé đã thay đổi. Bạn có đồng ý với giá mới?")
        else Pricing Rule Version Matches
            Svc->>Svc: Verify L8 & L7 exist, have cgv_status=="AVAILABLE", and complete couple_code="82" pair
            Svc->>Svc: Compute immutable price snapshot using server delta rules
            Svc->>DB: Query active local requests for overlap audit
            Svc->>DB: Pin snapshot, INSERT booking_requests, INSERT requested_seats (L8, L7), INSERT booking_status_history (to='NEW')
            DB-->>Svc: Commit ACID transaction
            Svc-->>API: BookingRequestReceipt (request_code, server price snapshot, overlap audit flag)
            API-->>FE: HTTP 201 Created (Receipt, Reference Code, Owner Contact — No Public Lookup URL)
            FE-->>Customer: Display receipt modal with Reference Code & Owner Contact details
        end
    end
```

### 9.3 CGV Seat-Map Retrieval, In-Memory Session & Snapshot Sequence Diagram

```mermaid
sequenceDiagram
    autonumber
    actor Customer as Customer (Browser)
    participant API as FastAPI Public API
    participant Snap as Snapshot & Cache Service
    participant Adapter as CGV Integration Adapter (httpx.AsyncClient + 15s Per-Attempt Deadline)
    participant Sess as In-Memory CGV Session Manager
    participant DB as PostgreSQL
    participant CGV as CGV Mobile Backend (cgv.vn)

    Customer->>API: GET /api/v1/public/showtimes/{showtime_id}/seatmap?cinema_id=006&date=2026-11-22
    API->>Snap: Check latest SeatMapSnapshot for showtime_id (TTL <= 45s)
    alt Fresh Snapshot Found (Age <= 45s)
        Snap->>DB: Load active local requests (NEW/CONTACTING/CONFIRMED/BOOKING_IN_PROGRESS) for showtime_id & active PricingRules
        Snap->>Snap: Overlay local_request_status ("NONE" | "PENDING_REQUEST") & current category delta prices onto snapshot grid
        Snap-->>API: Return seatmap_snapshot_id + pricing_rule_version + dual-status 3D grid + retrieved_at
    else Cache Miss or Snapshot Older than 45s
        Snap->>Adapter: fetch_live_seatmap(cinema_id="006", showtime_id, date="2026-11-22")
        Adapter->>Sess: get_in_memory_session()
        alt No In-Memory Token (Server Restart or First Request)
            Sess->>Sess: Acquire asyncio.Lock()
            Sess->>Adapter: execute_login(email, password)
            Adapter->>CGV: POST /api/customer/login (15s attempt deadline, HMAC signature from .env credentials)
            CGV-->>Adapter: LoginResponse (access_token, entity_id)
            Adapter-->>Sess: LoginResponse
            Sess->>Sess: Store u_token & customer_id in process memory ONLY (Never persisted to DB)
            Sess->>Sess: Release asyncio.Lock()
        end
        Sess-->>Adapter: Return (customer_id, u_token) from memory
        Adapter->>CGV: POST /api/ticket/seatmap (asyncio.timeout(15.0) per attempt, U-Token, date="20261122", HMAC signature)
        CGV-->>Adapter: SeatMapResponse
        alt Confirmed Auth-Expiration Error in SeatMapResponse
            Adapter->>Sess: refresh_expired_token() under asyncio.Lock()
            Sess->>Adapter: execute_login(email, password)
            Adapter->>CGV: POST /api/customer/login (15s attempt deadline)
            CGV-->>Adapter: Fresh credentials
            Adapter-->>Sess: Fresh u_token in process memory
            Adapter->>CGV: Retry POST /api/ticket/seatmap once (15s attempt deadline)
            CGV-->>Adapter: SeatMapResponse
        end
        Adapter->>Adapter: Normalize grid slots, map Empty->AVAILABLE / Sold->SOLD, extract adult real_price & couple_code
        Adapter->>DB: INSERT INTO seatmap_snapshots (id=seatmap_snapshot_id, pricing_rule_version, category_deltas_json, normalized_grid_json, retrieved_at, pricing_calculated_at)
        Snap->>DB: Query active local requests & PricingRules; overlay local_request_status & delta pricing
        Snap-->>API: Return seatmap_snapshot_id + pricing_rule_version + dual-status 3D grid + retrieved_at
    end
    API-->>Customer: HTTP 200 OK (seatmap_snapshot_id, pricing_rule_version, 3D Grid, Dual Statuses, Delta Prices, retrieved_at, Disclaimer)
```

### 9.4 Admin Request-Processing, CSRF Validation & Live Recheck Sequence Diagram

```mermaid
sequenceDiagram
    autonumber
    actor Owner as Project Owner (Admin)
    participant AdminUI as Admin Dashboard
    participant AdminAPI as FastAPI Admin API (JWT + CSRF Guard)
    participant Adapter as CGV Integration Adapter
    participant DB as PostgreSQL
    actor CGVApp as Official CGV App / Web (Manual Purchase)

    Owner->>AdminUI: Open Booking Request Detail (CGV3D-20261122-8F4A, status=NEW)
    AdminUI->>AdminAPI: GET /api/v1/admin/booking-requests/{id} (Cookie: admin_jwt)
    AdminAPI->>DB: Load request, requested_seats, submission_snapshot, overlapping_request_codes, history
    AdminAPI-->>AdminUI: Display request details, per-seat delta price snapshot & overlap warnings
    Owner->>AdminUI: Click "Recheck Live CGV Availability & Price"
    AdminUI->>AdminAPI: POST /api/v1/admin/booking-requests/{id}/recheck (Cookie: admin_jwt, Header: X-CSRF-Token)
    AdminAPI->>AdminAPI: Verify JWT cookie, Origin/Referer header & X-CSRF-Token match
    AdminAPI->>Adapter: fetch_live_seatmap(bypass_cache=True)
    Adapter-->>AdminAPI: Freshly fetched SeatMapSnapshot (source_type='ADMIN_LIVE_RECHECK')
    AdminAPI->>DB: Save new SeatMapSnapshot, update latest_recheck_snapshot_id & requested_seats.cgv_status_at_last_recheck
    AdminAPI-->>AdminUI: Show live verification (e.g. L8: AVAILABLE, L7: AVAILABLE, adult real_price unchanged, competing local requests)
    Owner->>AdminUI: Contact customer, confirm final price & transition NEW -> CONTACTING -> CONFIRMED
    AdminUI->>AdminAPI: PATCH /api/v1/admin/booking-requests/{id}/status (Header: X-CSRF-Token, final_confirmed_total_vnd)
    AdminAPI->>DB: Update status='CONFIRMED', final_confirmed_total_vnd & append BookingStatusHistory
    Owner->>AdminUI: Transition status CONFIRMED -> BOOKING_IN_PROGRESS (Header: X-CSRF-Token)
    Owner->>CGVApp: Manually book seats L8 & L7 using owner's personal CGV account outside the application
    CGVApp-->>Owner: Receive official CGV Booking Code
    Owner->>AdminUI: Transition status BOOKING_IN_PROGRESS -> COMPLETED (Header: X-CSRF-Token, cgv_order_reference)
    AdminUI->>AdminAPI: PATCH /api/v1/admin/booking-requests/{id}/status
    AdminAPI->>DB: Update status='COMPLETED', cgv_order_reference & append BookingStatusHistory
```

---

## 10. Security Model & Application Security Controls

> **Architectural Status:** The controls in Sections 10.1–10.6 are mandatory architectural requirements for Sprint 1 implementation and verification. Only the Sprint 0 `.env` secret externalization and `login()` stdout print removal in `src/cgv_mcp/server.py` have been implemented in code to date.

### 10.1 In-Memory CGV Credential & Session Protection
- `CGV_SIGNATURE_SECRET_KEY`, `CGV_EMAIL`, and `CGV_PASSWORD` are read exclusively from server environment variables.
- The active CGV `U-Token` (`access_token`) and `customer_id` (`entity_id`) are stored **only in backend process memory** inside `CGVSessionManager` and are wiped immediately upon process termination. They are never written to PostgreSQL, disk caches, logs, or error traces.
- All Public and Admin API responses pass through strict outbound Pydantic serialization that strips raw upstream CGV structures.

### 10.2 Admin Authentication & Defense-in-Depth CSRF Protection
- **Authentication:** Admin credentials are verified against Argon2id password hashes in `admin_users`. Upon login, the server issues a signed JWT (`HS256` with a 256-bit `APP_JWT_SECRET_KEY`, 12-hour TTL) stored in an `HttpOnly; Secure; SameSite=Lax; Path=/api/v1/admin` cookie.
- **CSRF Protection (ADR-10):** Because cookie-authenticated endpoints are vulnerable to Cross-Site Request Forgery if relied upon without explicit token verification, all state-changing Admin requests (`POST`, `PUT`, `PATCH`, `DELETE`) enforce three layered defenses:
  1. **Cryptographic CSRF Token (`X-CSRF-Token`):** On login (or via `GET /api/v1/admin/auth/csrf`), the backend generates a cryptographically bound CSRF token (HMAC of the admin JWT's `jti` session ID signed with `APP_CSRF_SECRET_KEY`). The frontend SPA includes this token in the custom `X-CSRF-Token` request header on every mutating request.
  2. **Strict `Origin` and `Referer` Header Validation:** Mutating requests must present an `Origin` (or `Referer`) header matching the configured `CORS_ALLOWED_ORIGINS` allowlist; requests with missing or mismatched origins are rejected with HTTP `403 Forbidden`.
  3. **Strict CORS Allowlist & `SameSite=Lax` Cookies:** `CORSMiddleware` allows credentials only for the exact configured frontend origin (`https://<production-domain>`), never a wildcard (`*`).

### 10.3 Public API Abuse, Payload & Anti-Automation Controls
- **Endpoint Rate Limiting:**
  - `POST /api/v1/public/booking-requests`: Max **5 requests per 10 minutes per IP** (and max 3 active pending requests per phone number) to mitigate inventory-warning spam.
  - `GET /api/v1/public/showtimes/{id}/seatmap`: Max **30 requests per minute per IP**, served from the 30–45s snapshot cache so client bursts never amplify into upstream CGV requests.
  - `POST /api/v1/admin/auth/login`: Max **5 failed attempts per 15 minutes per IP**.
- **Payload Size & Input Validation:**
  - Reverse proxy and FastAPI middleware enforce a **16 KB maximum request body size** on all `/api/v1/public/*` endpoints.
  - Strict field bounds: `customer_name` (2–80 chars), `customer_phone` (normalized Vietnamese phone format regex `^0[35789][0-9]{8}$`), `customer_note` (max 500 chars, HTML tags stripped), `requested_seat_codes` (1–8 valid seat codes matching `^[A-Z][0-9]{1,2}$`).
- **Safe Error Handling:** Unhandled exceptions and upstream CGV errors return generic client error codes (`UPSTREAM_CGV_UNAVAILABLE`, `SEATMAP_SNAPSHOT_EXPIRED`, `PRICING_RULE_VERSION_MISMATCH`) without exposing stack traces, internal URLs, tokens, or signatures.

### 10.4 Customer PII Minimization & Configurable Retention Policy
- **Data Minimization:** No customer accounts, passwords, email addresses, national IDs, or payment details are collected. Only `customer_name`, `customer_phone`, `customer_contact_channel`, and optional `customer_note` are stored on `booking_requests`.
- **Log Masking:** Phone numbers are masked in all application logs (`090***456`), and full customer request bodies are never logged.
- **Separation of Operational History vs. PII Retention:**
  - Once a booking request reaches a terminal status (`COMPLETED`, `REJECTED`, or `CANCELLED`) and ages past a configurable retention period (`PII_RETENTION_DAYS` in `system_configs`), the `RetentionService` anonymizes personal fields:
    - `customer_name` $\rightarrow$ `"[REDACTED]"`
    - `customer_phone` $\rightarrow$ `"[REDACTED]"`
    - `customer_note` $\rightarrow$ `NULL`
    - `is_pii_anonymized` $\rightarrow$ `True`, `pii_anonymized_at` $\rightarrow$ `now()`
  - Non-PII operational and financial columns (`request_code`, `showtime_id`, `requested_seats`, `cgv_original_total_vnd`, `total_applied_delta_vnd`, `owner_selling_total_vnd`, `final_confirmed_total_vnd`, `status`, timestamps) remain intact for accounting and analytics.

### 10.5 Security Review of Historical Signing Key & Git History Exposure

During the Sprint 0 repository audit, inspection of the Git commit graph identified that the CGV mobile HMAC signing key appeared as a hardcoded string in historical commits:
- `a8f0ef5` (*Initial commit*)
- `f70b76c` (*Added features and README*)
- `10764e3` (*Continue to fix models definitions*)

**Mandatory Security Findings & Operational Rules:**
1. **`.gitignore` Does Not Purge Historical Commits:** Adding `.env` to `.gitignore` and removing the hardcoded constant from the current working tree (`src/cgv_mcp/server.py`) prevents future leaks, but **does not remove the key from historical Git objects** (`git log -p`).
2. **Audit of Historical Credentials & Tokens:** A full diff search across all 13 commits in the local repository confirmed that **no personal CGV account credentials (`email`/`password`), customer access tokens (`U-Token`), or customer PII were ever committed** to the repository's Git history. However, if the project owner has ever stored personal credentials or tokens in any other branch, fork, or deployment environment, those credentials/sessions must be rotated and revoked immediately by changing the CGV account password.
3. **Repository Visibility & Safe Handling:** The cloned repository's remote origin (`https://github.com/t-rekttt/cgv-mcp.git`) is a public upstream repository where the mobile application signing key was originally published. Even though that static key was extracted from a public mobile app binary, our production repository and deployment must treat `CGV_SIGNATURE_SECRET_KEY` strictly as a confidential server-side environment secret, must never print or reproduce the key in documentation or logs, and must host the new CGV 3D application repository in a **private Git repository** without carrying over untrusted upstream commit history if a clean repository initialization is preferred.
4. **No Destructive Git History Rewriting Without Explicit Approval:** Git history rewriting (`git filter-repo` or force-pushing) has intentionally **not** been executed in Sprint 0 and must only be performed if explicitly directed by the project owner.

---

## 11. Deployment Model (Low-Cost Initial Production)

| Component | Recommended Hosting Tier | Configuration & Security Details |
|---|---|---|
| **Frontend Hosting (Customer + Admin SPA)** | **Cloudflare Pages** or **Vercel** (Free Tier) | Serves static Vite bundle (`dist/`) over global CDN with automatic HTTPS/TLS 1.3. Lazy-loads Three.js / R3F bundle only on the seat-selection page. |
| **Backend Hosting (FastAPI + `cgv_mcp`)** | **Single VPS (Hetzner / DigitalOcean 1 vCPU, 1–2 GB RAM)** or **Render / Railway Container** | Runs a **single-process async worker** (`uvicorn backend.main:app --workers 1`) behind **Caddy** or **Nginx** reverse proxy with Let's Encrypt HTTPS. Running a single worker process guarantees that the in-memory `CGVSessionManager` holds one coherent `U-Token` without database token persistence. |
| **PostgreSQL Hosting** | **Neon Serverless PostgreSQL** or **Supabase** (Free/Starter Tier) or co-located Docker Postgres | Enforces TLS connections (`sslmode=require`), automated daily backups, and weekly `pg_dump` snapshots. Stores zero CGV tokens or passwords. |
| **Environment Variable Management** | Platform Secret Store / Restricted `.env` (`chmod 600`) | Injects `CGV_SIGNATURE_SECRET_KEY`, `CGV_EMAIL`, `CGV_PASSWORD`, `DATABASE_URL`, `APP_JWT_SECRET_KEY`, `APP_CSRF_SECRET_KEY`, and `CORS_ALLOWED_ORIGINS`. |
| **Logging & Monitoring** | Structured JSON Logging + **Uptime Kuma / BetterStack** | Logs request latencies, HTTP status codes, and upstream CGV health while masking phone numbers (`090***456`) and redacting all auth headers/tokens. |

---

## 12. Technical & Operational Risks and Mitigations

| Risk | Likelihood | Impact | Mitigation Strategy |
|---|---|---|---|
| **1. Owner In-Memory CGV `U-Token` Expiration or Backend Restart** | High | Medium | `CGVSessionManager` holds the session in memory only; on startup or upon receiving a confirmed auth-expiration error from `get_seatmap`, it acquires an `asyncio.Lock()`, re-authenticates once using `.env` credentials (`CGV_EMAIL`, `CGV_PASSWORD`), updates in-memory state, and retries `get_seatmap` once. |
| **2. Upstream CGV Latency Spikes & Socket Hanging** | Medium | High | `CGVAdapter` implements an explicit `httpx.AsyncClient` socket-phase timeout configuration (`connect=5.0s`, `read=10.0s`, `write=5.0s`, `pool=5.0s`) with each individual HTTP network attempt wrapped in an explicit **15.0-second attempt deadline** (`asyncio.timeout(15.0)`). Retries are strictly bounded to 1 initial attempt + max 2 retries (max 3 total attempts) with jittered exponential backoff (0.5s, 1.5s) between attempts on transient idempotent read failures only, bounding cumulative worst-case upstream latency to ~47.3s. Non-idempotent operations (`login`) are never retried on network failure. |
| **3. Overlapping Customer Requests for the Same Available Seat** | High (by design) | Medium | Seats with an active local request (`NEW`, `CONTACTING`, `CONFIRMED`, `BOOKING_IN_PROGRESS`) remain selectable if CGV reports `AVAILABLE`, display the explicit warning `"Đang có yêu cầu khác cho ghế này"`, and log competing `request_code` values in `overlapping_request_codes_json` so the owner can arbitrate fairly after a live recheck. |
| **4. Price Drift Between Viewing Seat Map and Request Submission** | Medium | Medium | The client submits the global `pricing_rule_version`. If the owner updated `configured_delta_vnd` for any category while the customer was selecting seats, the global version increments atomically, the backend detects the version mismatch against the current global version, and rejects the request with HTTP 409 Conflict (`PRICING_RULE_VERSION_MISMATCH`), comparing snapshot historical prices with current rules and triggering a frontend dialog for customer re-confirmation of the updated total. |
| **5. Duplicate Booking Requests from Double-Clicks or Network Retries** | High | Medium | Enforces client-supplied `Idempotency-Key` (`UUIDv4`) with a unique database constraint on `booking_requests.idempotency_key` and canonical SHA-256 payload hash verification, returning existing receipts on duplicate submissions. |
| **6. CSRF Attacks Against Cookie-Authenticated Admin Dashboard** | Medium | High | Enforces cryptographic `X-CSRF-Token` header verification, strict `Origin`/`Referer` validation, strict CORS allowlisting, and `HttpOnly; Secure; SameSite=Lax` cookies on all mutating Admin endpoints. |

---

## 13. MVP Implementation Roadmap

- **Phase 1 — Backend Foundation, Security & CGV Adapter (Sprint 1A):**
  - Initialize FastAPI application, SQLAlchemy 2.0 ORM models, and Alembic migrations for PostgreSQL.
  - Implement `CGVSessionManager` (in-memory-only owner session with `asyncio.Lock()`) and `CGVAdapter` (shared `httpx.AsyncClient`, 15.0s per-attempt deadline, bounded retries [1 initial + max 2 retries], and ISO date conversion).
  - Implement `CGVNormalizer` (grid slot preservation, `Empty`/`Sold` mapping, adult `real_price` extraction, `couple_code` pairing), `PricingService` (fixed VND delta per seat category with centralized global `pricing_rule_version` tracking and mismatch detection), and `SnapshotService` (historical price reproduction).
- **Phase 2 — Public & Admin REST APIs with Security Controls (Sprint 1B):**
  - Implement Public API endpoints (`/config`, `/movies`, `/cinemas`, `/showtimes`, `/showtimes/{id}/seatmap`, and snapshot-validated idempotent `POST /booking-requests` with price version checking).
  - Implement Admin authentication (`HttpOnly` JWT cookies + Argon2id), CSRF protection (`X-CSRF-Token` + `Origin`/`Referer` checks), live cache-bypassing CGV recheck, status state machine transitions, post-confirmation price adjustments with audit trails, delta pricing rule management, and configurable PII retention anonymization.
- **Phase 3 — Customer 3D Frontend (Sprint 2A):**
  - Scaffold React + TypeScript + Vite SPA.
  - Build 3D auditorium view (`Three.js` / `React Three Fiber`), dual-status seat rendering (`cgv_status` + `local_request_status` warning `"Đang có yêu cầu khác cho ghế này"`), atomic `couple_code` Sweet Box selection, side-by-side adult CGV price vs. owner delta selling price display, price update re-confirmation dialog, and idempotent booking request receipt modal.
- **Phase 4 — Admin Dashboard & Verification (Sprint 2B):**
  - Build Admin Dashboard views (Overview with in-memory CGV session health, Request Queue with overlap badges, Request Detail with Live CGV Recheck button, Status Workflow controls, Price Adjustment modals with audit logging, Category Delta Pricing Manager, and System/Retention Settings).
  - Execute security, idempotency, CSRF, price-mismatch, and end-to-end integration test suites.

---

## 14. Record of Approved Product Decisions & Open Operational Questions

### 14.1 Confirmed Owner Decisions (Closed)

| Reference | Topic | Confirmed Decision |
|---|---|---|
| **ADR-05** | **Pricing Formula** | **Fixed VND Delta per Seat Category** (`owner_selling_price_vnd = cgv_original_price_vnd + configured_delta_vnd`) with independent signed deltas (`+`, `0`, `-`) for `Standard`, `VIP`, and `Sweet Box`. |
| **ADR-06** | **U22 Price Handling** | **Always Use Adult Price Baseline** (`Seat.real_price`). Ignore `price_u22` in MVP pricing calculations and hide U22 options from the customer UI. |
| **ADR-07** | **Sweet Box Pricing & Pairing** | **Per-Seat Calculation & Atomic Pair Validation.** Use per-seat `real_price` + per-seat Sweet Box delta; sum both seats for the pair total; enforce complete `couple_code` pair selection in frontend and backend. |
| **ADR-08** | **Overlapping Local Requests** | **Warn, Do Not Block.** Keep `AVAILABLE` CGV seats selectable when another active local request (`NEW`, `CONTACTING`, `CONFIRMED`, `BOOKING_IN_PROGRESS`) exists; display `"Đang có yêu cầu khác cho ghế này"` and record an overlap audit trail. |
| **ADR-09** | **Public Request Lookup** | **Removed.** Customers receive an immediate post-submission receipt and reference code; no public lookup endpoint is exposed. |

### 14.2 Remaining Implementation Prerequisites Before Starting Sprint 1A

1. **Owner CGV Service Account Credentials in `.env`:**
   - Provide a valid owner CGV account (`CGV_EMAIL` and `CGV_PASSWORD`) in the local/server `.env` file for `CGVSessionManager` to authenticate in-memory `get_seatmap` requests.
2. **Initial Seed Values for Category Deltas & Thresholds:**
   - Confirm initial seed values for `configured_delta_vnd` (`STANDARD`, `VIP`, `SWEET_BOX`), `SEATMAP_SNAPSHOT_MAX_AGE_SECONDS` (default: `300` seconds), and `PII_RETENTION_DAYS` (to be configured in `system_configs`).
3. **Private Repository Initialization:**
   - Confirm whether Sprint 1A code should be committed into a newly initialized private Git repository so historical commits (`a8f0ef5`, `10764e3`) from the public `cgv-mcp` clone are not carried into your private production repo history.

### 14.3 Open Questions Awaiting Project Owner Input

1. **Initial Seed Deltas:** What initial numeric values (in VND) should be seeded in `pricing_rules` for `Standard`, `VIP`, and `Sweet Box` seats at launch (e.g., `0 VND` for parity, or specific markup/discount amounts)?
2. **PII Retention Window (`PII_RETENTION_DAYS`):** What retention period should be configured in `system_configs` before the background maintenance task redacts customer name, phone, and notes from terminal booking requests (e.g., 30 days, 60 days, or 90 days)?
3. **Git History Strategy:** Do you prefer initializing a fresh private Git repository for the CGV 3D application project before Sprint 1A begins, or continuing in the current repository while keeping `.env` strictly gitignored?
