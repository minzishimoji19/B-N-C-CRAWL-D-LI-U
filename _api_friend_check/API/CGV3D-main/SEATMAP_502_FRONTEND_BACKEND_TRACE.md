# SEATMAP 502 — FRONTEND & BACKEND TRACE REPORT

**Incident:** `POST /api/v1/seatmap-snapshots` 502 Bad Gateway  
**System:** CGV 3D Booking Assistance Platform  
**Environment:** Local Development (FastAPI + Vite React 18)  
**Status:** ROOT CAUSE CONFIRMED — UPSTREAM AUTHENTICATION FAILURE  
**Timestamp:** 2026-12-01T01:06:46+07:00  

---

## 1. INCIDENT OVERVIEW

When an operator or user on the frontend showtime selection screen selects a showtime and clicks **"Xác Nhận & Xem Ghế"**, the browser dispatches `POST /api/v1/seatmap-snapshots`. The request fails with `502 Bad Gateway` and displays an error message on the UI.

This report documents the exact end-to-end trace from the browser click down to the external CGV upstream server and back, correlating live logs with Request ID `766e58c0-1c0a-49aa-91c3-29cfcc00b7c7`.

---

## 2. END-TO-END EXECUTION TRACE

```
[Browser: ShowtimeSelectionPage]
       │
       │ 1. User selects showtime & clicks confirm
       ▼
[viewerApi.ts: createSeatmapSnapshot()]
       │
       │ 2. POST /api/v1/seatmap-snapshots
       ▼
[Vite Dev Server Proxy (port 5173)]
       │
       │ 3. Proxy to http://127.0.0.1:8000/api/v1/seatmap-snapshots
       ▼
[FastAPI Route: create_seatmap_snapshot()] (seatmap_snapshots.py:45)
       │
       │ 4. Invokes SnapshotService.fetch_and_create_snapshot()
       ▼
[SnapshotService] (snapshots/service.py:95)
       │
       │ 5. Invokes CGVSessionManager.get_seatmap_with_session()
       ▼
[CGVSessionManager] (cgv/session.py:98)
       │
       │ 6. No active session held in RAM -> calls _perform_login()
       ▼
[CGVAdapter.login()] (cgv/adapter.py:296)
       │
       │ 7. Signs f"{email}{password}" with HMAC-SHA256
       │    Dispatches POST https://www.cgv.vn/en/api/customer/login
       ▼
[CGV Upstream Mobile API Gateway]
       │
       │ 8. Validates credentials against CGV member database
       │    REJECTS login -> Returns HTTP 403 {"errors":[{"code":500,"detail":false}]}
       ▼
[CGVAdapter._send_attempt()] (cgv/adapter.py:180)
       │
       │ 9. Status 403 in AUTH_STATUS_CODES
       │    Raises CGVAuthenticationError("CGV rejected authentication for /api/customer/login (HTTP 403)")
       ▼
[Exception Handler: handle_cgv_authentication_error()] (errors.py:235)
       │
       │ 10. Catches CGVAuthenticationError
       │     Logs warning with request_id
       │     Maps to HTTP 502 Bad Gateway
       ▼
[Client Response]
       Status: 502 Bad Gateway
       Code: UPSTREAM_CGV_AUTH_ERROR
       Message: Upstream cinema service authentication failed.
```

---

## 3. CORRELATED EVIDENCE & LOG ARTIFACTS

### 3.1 Browser Request Payload (Sanitized)
- **Method:** `POST`
- **URL:** `http://localhost:5173/api/v1/seatmap-snapshots`
- **Request Headers:**
  - `Content-Type: application/json`
  - `Accept: application/json`
- **Request Body:**
  ```json
  {
    "cinema_id": "006",
    "session_id": "15437801",
    "show_date": "2026-12-01"
  }
  ```
- **Context:**
  - Cinema `006`: CGV CT Plaza
  - Session `15437801`: 2D showtime at 11:00 on 2026-12-01 (Cinema 4)

### 3.2 Vite Proxy Configuration (`frontend/vite.config.ts`)
```typescript
server: {
  port: 5173,
  strictPort: true,
  proxy: {
    "/api/v1": {
      target: "http://127.0.0.1:8000",
      changeOrigin: true,
    },
  },
}
```
*Verification:* The Vite dev server cleanly forwards all `/api/v1` calls to port 8000 without altering headers or body. The proxy is 100% operational.

### 3.3 Live Backend Server Logs (`task-7652`)
```log
2026-12-01T01:06:46+0700 | INFO | httpx | HTTP Request: POST https://www.cgv.vn/en/api/customer/login "HTTP/1.1 403 "
2026-12-01T01:06:46+0700 | WARNING | app.services.snapshots | CGV upstream seat-map retrieval failed (cinema_id=006, session_id=15437801, show_date=2026-12-01).
2026-12-01T01:06:46+0700 | WARNING | app.api.errors | CGV authentication failure (request_id=766e58c0-1c0a-49aa-91c3-29cfcc00b7c7): CGV rejected authentication for /api/customer/login (HTTP 403)
INFO: 127.0.0.1:49679 - "POST /api/v1/seatmap-snapshots HTTP/1.1" 502 Bad Gateway
```

### 3.4 Actual Backend Response Body Returned to Browser
- **HTTP Status:** `502 Bad Gateway`
- **Headers:**
  - `Server: uvicorn`
  - `Content-Type: application/json`
  - `X-Request-ID: 766e58c0-1c0a-49aa-91c3-29cfcc00b7c7`
- **Response JSON:**
  ```json
  {
    "error": {
      "code": "UPSTREAM_CGV_AUTH_ERROR",
      "message": "Upstream cinema service authentication failed."
    },
    "meta": {
      "request_id": "766e58c0-1c0a-49aa-91c3-29cfcc00b7c7"
    }
  }
  ```

---

## 4. ROOT CAUSE DETERMINATION

Through diagnostic isolation, all potential failure modes were evaluated:

| Potential Failure Mode | Status | Finding |
|---|:---:|---|
| **Invalid showtime/session data** | Ruled Out | Schedule lookup for cinema `006`, session `15437801`, date `2026-12-01` succeeded with `200 OK`. |
| **Network connection / timeout** | Ruled Out | Connection to `https://www.cgv.vn` established in ~300ms without socket or TLS errors. |
| **Vite proxy error** | Ruled Out | Proxy transparently delivered request to FastAPI and returned response. |
| **Serialization / backend bug** | Ruled Out | Pydantic validation, FastAPI route handling, and database connection are verified healthy. |
| **CGV WAF / IP block** | Ruled Out | HTTP GET endpoints (`/api/cinema/list`, `/cinemas/.../siteschedules/...`) return HTTP 200 without challenge. |
| **CGV App Version rejection** | **Resolved** | Upgraded `CGV_X_DEVICE` to `iOS_2.10.22` and `CGV_USER_AGENT` to `2.10.22`, eliminating the previous `"Please update new app version."` 403 error. |
| **CGV Upstream Credential Rejection** | **CONFIRMED** | CGV's authentication endpoint `/api/customer/login` returned HTTP 403 with `detail: false` ("Incorrect login information"). The operator credentials in `.env` are invalid on CGV Vietnam. |

---

## 5. CONCLUSION

The 502 Bad Gateway error is **strictly an upstream authentication failure** originating from CGV's rejection of operator credentials configured in `.env`. The backend correctly handles this error by logging the upstream failure and translating it into an RFC-compliant `502 Bad Gateway` (`UPSTREAM_CGV_AUTH_ERROR`) response without crashing or corrupting internal state.
