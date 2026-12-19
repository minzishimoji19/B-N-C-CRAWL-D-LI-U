# SPRINT 3.4.1 — BROWSER RUNTIME VERIFICATION REPORT

**Project:** CGV 3D Booking Assistance Platform  
**Sprint:** 3.4.1  
**Verification Mode:** Real Headless Google Chrome (`chrome.exe --headless=new`) driven via Chrome DevTools Protocol (CDP)  
**Environment:** Isolated PostgreSQL schema (`verify_s341_62d4c978`, cleaned up after run; dev schema untouched), FastAPI + Uvicorn on `http://127.0.0.1:8011`, Vite dev server on `http://localhost:5174`  
**Status:** ALL 13 WORKFLOW STEPS + REGRESSION CHECKS PASSED (0 Console Errors)

---

## 1. BROWSER RUNTIME vs AUTOMATED COMPONENT TESTS

- **Automated Component Tests (`vitest` / `jsdom`):** Run in simulated DOM with mocked `ApiClient` to assert component logic and edge cases deterministically in CI.
- **Browser Runtime Verification (This Report):** Executed in a genuine Google Chrome binary (`v24.19.0` Node CDP driver against `C:\Program Files\Google\Chrome\Application\chrome.exe`) talking over real HTTP/CORS to a live FastAPI backend backed by a real Alembic-migrated PostgreSQL schema (`0009`), with zero mocked API responses.
*(Note: The `chrome_devtools` MCP wrapper could not attach to the user's open desktop Chrome profile because `DevToolsActivePort` was absent; therefore an isolated headless Chrome instance on CDP port `9223` was used without disturbing the user's browser session.)*

---

## 2. STEP-BY-STEP BROWSER VERIFICATION LOG

Seeded Test Data in `verify_s341_62d4c978`:
- **Request 1 (`c2245330-cd57-4fab-94e7-eb95268c280e`):** `"Nguyen Van Minh"`, ordinary seat `00100101` (`80.000 đ` vs CGV `85.000 đ`) + Sweet Box pair `[01200701+01200801]` (`280.000 đ` vs CGV `300.000 đ`), Agreed Total `360.000 đ` (CGV `385.000 đ`).
- **Request 2 (`0eaf75e3-1605-46b1-85f0-9772ae4a7d68`):** `"Tran Thi Lan"`, ordinary seat `00100201` (`82.000 đ` vs CGV `85.000 đ`).

| Step | Action Performed in Real Chrome | Observed Runtime Result | Verification Level | Screenshot Evidence |
|---|---|---|---|---|
| **1** | Navigate to `http://localhost:5174/admin/booking-requests` | Auth screen `"Bảng Điều Khiển Tư Vấn Viên"` rendered. `localStorage` and `sessionStorage` empty (`[]`). | Browser/runtime verified | — |
| **2** | Enter `verify-s341-admin-key-2026` into `#admin-api-key-input` and submit | Transitioned to `"OPERATOR ACTIVE"` dashboard. `localStorage.length === 0`, `sessionStorage.length === 0`. | Browser/runtime verified | — |
| **3** | Load Booking Request list | `GET /api/v1/admin/booking-requests` returned `200 OK`. Both rows rendered with masked phones (`0912***678`, `0988***655`) and totals (`360.000 đ`, `82.000 đ`). | Browser/runtime verified | `s341_1_dashboard_list.png` |
| **4** | Click `"Xử lý & Chi tiết →"` on Request 1 | Navigated to `/admin/booking-requests/c2245330-cd57-4fab-94e7-eb95268c280e`. `GET` returned `200 OK`. Rendered unmasked phone `0912345678`, email `minh@example.com`, note, Sweet Box pair `[01200701+01200801] (280.000 đ)`, `Version: v1`, `CHỜ TIẾP NHẬN`. Only `CLAIM` & `CANCEL_OPERATOR` enabled. | Browser/runtime verified | `s341_2_request_detail.png` |
| **5** | Click `"1. Tiếp Nhận (Claim Request)"` -> `"Xác Nhận Cập Nhật"` | `PATCH` returned `200 OK`. Status updated to `ĐANG XÁC MINH`, `Version: v2`, operator `op_minh_01`. `REQUEST_PAYMENT`, `CONFIRM_PAYMENT`, and `COMPLETE_FULFILLMENT` remained **disabled**. | Browser/runtime verified | `s341_3_verification_state.png` |
| **6** | Confirm Availability (`"2. Xác Nhận Còn Ghế CGV"`) with internal verification notes | `PATCH` returned `200 OK`. Status updated to `ĐÃ XÁC NHẬN GHẾ` (`AVAILABILITY_CONFIRMED`), `Version: v3`. `CONFIRM_PAYMENT` and `COMPLETE_FULFILLMENT` remained **disabled**. | Browser/runtime verified | — |
| **7** | Request Payment (`"3. Yêu Cầu KH Thanh Toán"`) with VietQR public instructions | `PATCH` returned `200 OK`. Status updated to `CHỜ KH THANH TOÁN` (`AWAITING_CUSTOMER_PAYMENT`), `Version: v4`, `CHƯA THANH TOÁN`. `COMPLETE_FULFILLMENT` remained **disabled**. | Browser/runtime verified | `s341_4_awaiting_payment_state.png` |
| **8** | Confirm Manually Verified Payment (`"4. Xác Nhận Tiền Đã Vào TK"`) with `VCB-FT261130-889900` | `PATCH` returned `200 OK`. Status badge updated to `✓ ĐÃ THANH TOÁN`, `Version: v5`. Button `"5. Nhập Mã CGV & Xuất Vé Hoàn Tất"` became **enabled**; `"4. Xác Nhận Tiền Đã Vào TK"` became **disabled**. | Browser/runtime verified | — |
| **9** | Complete Fulfillment (`"5. Nhập Mã CGV & Xuất Vé Hoàn Tất"`) with `CGV-VN-20261130-77441`, `op_minh_01` (read-only), ISO timestamps, `ZALO`, `0912345678`, `ZALO-MSG-20261130-5566`, `VCB-FT261130-889900` | `PATCH` returned `200 OK`. Transitioned to `HOÀN TẤT ĐẶT VÉ` (`FULFILLED`), `Version: v6`. All 8 fulfillment fields and complete 6-entry Audit Trail timeline rendered cleanly. | Browser/runtime verified | `s341_5_fulfilled_state.png` |
| **10** | Full browser reload (`Page.reload`) and re-authenticate | Reload cleared RAM API key (security prompt shown). After re-entering key, Request 1 loaded from PostgreSQL in `HOÀN TẤT ĐẶT VÉ`, `Version: v6`, preserving `CGV-VN-20261130-77441`, `VCB-FT261130-889900`, `ZALO-MSG-20261130-5566`, and `360.000 đ` Sweet Box pricing. | Browser/runtime verified | — |
| **11** | Invalid transition check while in `UNDER_VERIFICATION` (v2): `PATCH` with `action: "REQUEST_PAYMENT"` | Backend rejected with **HTTP 409** (`INVALID_STATE_TRANSITION`). Also tested `401` (wrong admin key), `403` (`rogue_operator`), and `422` (missing `X-Operator-Id`). Request 1 stayed untouched at `UNDER_VERIFICATION` v2. | Browser/runtime verified & API integration verified | — |
| **12** | Simulated 409 concurrency conflict on Request 2 (`0eaf75e3...`) | Loaded Request 2 at `v1`. Concurrent `PATCH` as `op_linh_hn` advanced DB to `v2`. Stale UI submitted `CLAIM` with `expected_version_id: 1` -> backend returned **HTTP 409**; UI displayed modal alert `"Xung đột trạng thái hoặc phiên làm việc (409 Conflict - REQUEST_CONCURRENCY_CONFLICT): Expected version_id 1, but current version_id is 2."`. | Browser/runtime verified | `s341_6_conflict_409.png` |
| **13** | Confirm terminal request is read-only | After Step 9 & reload on `FULFILLED` Request 1: terminal warning banner shown and **all 8 workflow action buttons disabled**. | Browser/runtime verified | `s341_5_fulfilled_state.png` |
| **14** | Navigate to `"Báo Giá"` (`/admin/quotes`) | Sprint 2.7 Admin Quote Dashboard loaded cleanly (`200 OK`) displaying both `ACCEPTED` quotes (`82.000 đ` and `360.000 đ`) with zero console errors. | Browser/runtime verified | `s341_7_quotes_regression.png` |

---

## 3. CAPTURED SCREENSHOT ARTIFACTS

All 7 PNG screenshots are saved in the conversation artifact directory `C:\Users\anhsp\.gemini\antigravity\brain\435dd192-8d7a-4718-a65c-d43f8750d8e8\`:
1. `s341_1_dashboard_list.png` — Dashboard list with masked PII & filters
2. `s341_2_request_detail.png` — Request 1 detail (`PENDING_REVIEW`, Sweet Box breakdown, strict button states)
3. `s341_3_verification_state.png` — Request 1 in `UNDER_VERIFICATION` (`Version: v2`)
4. `s341_4_awaiting_payment_state.png` — Request 1 in `AWAITING_CUSTOMER_PAYMENT` (`Version: v4`)
5. `s341_5_fulfilled_state.png` — Request 1 in `FULFILLED` (`Version: v6`, terminal banner, all buttons locked, full audit timeline)
6. `s341_6_conflict_409.png` — Simulated `409 Conflict` alert in action modal on Request 2
7. `s341_7_quotes_regression.png` — Sprint 2.7 Quotes Dashboard regression check
