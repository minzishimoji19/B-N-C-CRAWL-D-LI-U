# SPRINT 2.3 — WEBGL CONTEXT LIFECYCLE & BACKEND CINEMA API 500 RUNTIME BUGFIX REPORT

**Project:** CGV 3D Booking Assistance Platform  
**Sprint:** 2.3 Bugfix  
**Date:** 2026-11-23  
**Status:** ALL FIXES IMPLEMENTED & PASSING AUTOMATED VERIFICATION  
**Scope:** Runtime Bug Investigation and Root-Cause Elimination  

---

## 1. Executive Summary

During browser runtime verification of Sprint 2.3 (3D Viewer Engine & Procedural Graybox Scene), two critical independent issues were identified:

1. **Problem A (WebGL Context Exhaustion):** Browser console repeatedly emitted `WARNING: Too many active WebGL contexts. Oldest context will be lost.`, followed by `THREE.WebGLRenderer: Context Lost.`, `Context Restored.`, and `WEBGL_lose_context extension not supported.`. The UI flipped into the context lost fallback repeatedly.
2. **Problem B (Backend API HTTP 500 on `GET /api/v1/cinemas`):** `GET /api/v1/cinemas` failed with HTTP 500 Internal Server Error when upstream network transport issues arose or serialization errors occurred, displaying `Backend Connectivity Error: Request failed with HTTP status 500. Code: HTTP_500` in the application shell.

Both issues have been investigated to their fundamental root causes and permanently fixed without altering existing business rules, database schemas, migrations, coordinate conventions, or API contracts.

---

## 2. Root Cause Analysis

### Problem A — WebGL Context Exhaustion Root Cause

The WebGL context churn was triggered by a compounding chain of four architectural flaws:

1. **Uncached WebGL Feature Detection on Every Render:**
   In `frontend/src/features/viewer/components/ViewerCanvas.tsx`, `detectWebGLSupport()` was called inside the component render body:
   ```typescript
   const isWebglAvailable = webglSupportedOverride !== undefined ? webglSupportedOverride : detectWebGLSupport();
   ```
   Every call executed:
   ```typescript
   const canvas = document.createElement("canvas");
   const gl = canvas.getContext("webgl2") ?? canvas.getContext("webgl") ?? canvas.getContext("experimental-webgl");
   return Boolean(gl);
   ```
   This allocated an actual GPU WebGL context on every single render without caching the result or releasing the context via `WEBGL_lose_context.loseContext()`.

2. **High-Frequency Store Mutation at 60 FPS in `useViewerPerformance`:**
   In `frontend/src/features/viewer/hooks/useViewerPerformance.ts`, the R3F `useFrame` callback called `viewerStore.updatePerformanceMetrics(...)` on every frame with `lastFrameTimeMs: Number((deltaSeconds * 1000).toFixed(2))`. Because frame deltas vary each tick (e.g., 16.67ms, 16.71ms, 16.65ms), the store state was updated 60 times per second even in `frameloop="demand"` mode during active scene interactions.

3. **Indiscriminate Store Subscription in Parent Component (`ViewerRoutePlaceholder`):**
   `ViewerRoutePlaceholder.tsx` subscribed to the entire store state with `const state = useViewerStore((s) => s, store);`. Consequently, any state mutation anywhere in the store (including 60 FPS performance metric updates, hover changes, or toolbar selections) caused `ViewerRoutePlaceholder` to re-render, cascading a re-render to `<ViewerCanvas />`.
   
   **Combined effect:** ~60 new WebGL contexts were created every second. Within ~260 milliseconds, the browser's hard limit of 8–16 active WebGL contexts was exceeded. The browser forcibly evicted the oldest context (the active `<Canvas />` context), dispatching `webglcontextlost`.

4. **Destructive Canvas Unmounting on Context Loss:**
   When `webglcontextlost` fired, `setContextLost(true)` conditionally switched branches and unmounted the `<Canvas />` element. This tore down the canvas DOM node before the browser and Three.js could dispatch `webglcontextrestored`. Furthermore, clicking "Restore 3D Context" re-mounted `<Canvas />`, immediately triggering another render cycle of context creations and infinite context exhaustion.

---

### Problem B — Backend API HTTP 500 on `GET /api/v1/cinemas` Root Cause

The investigation traced `GET /api/v1/cinemas` through FastAPI router, dependencies, CGV transport adapter, normalizer, and error handlers:

1. **Uncaught HTTPX Transport & Network Errors in `CGVAdapter._send_attempt`:**
   In `src/app/integrations/cgv/adapter.py`, `_send_attempt` caught only `(TimeoutError, httpx.TimeoutException)` and `(httpx.ConnectError, httpx.NetworkError, httpx.RemoteProtocolError)`. Other common transport and protocol errors—such as `httpx.ReadError` (e.g. connection reset by peer on Windows), `httpx.WriteError`, `httpx.CloseError`, `httpx.LocalProtocolError`, `httpx.TransportError`, and generic `httpx.HTTPError`—escaped `_send_attempt`.
   Because `errors.py` did not handle these raw exceptions, they bubbled up to Starlette's server error middleware, causing an unhandled HTTP 500.

2. **Schema Serialization Unprotected Outside Exception Block:**
   In `src/app/api/routes/cinemas.py`:
   ```python
   raw_response = await adapter.get_cinema_list()
   try:
       normalized = normalizer.normalize_cinemas(raw_response)
   except Exception as exc:
       raise SnapshotNormalizationError(...)
   items = [CinemaSchema.from_normalized(c) for c in normalized]
   ```
   The `CinemaSchema.from_normalized(c)` serialization loop was outside the `try ... except` block. Any validation or type error raised during response schema construction was unhandled and generated an HTTP 500.

3. **Absence of a Top-Level `Exception` Catch-All Handler:**
   `src/app/api/errors.py` registered handlers for 25+ domain exceptions, but lacked a catch-all handler for `Exception`. Unhandled exceptions bypassed the application's standard error response envelope (`{ "error": { "code": "...", "message": "..." }, "meta": { "request_id": "..." } }`). When FastAPI returned a bare `{"detail": "Internal Server Error"}` or plain-text 500, the frontend API client received no structured error code, defaulting to `code: "HTTP_500"`, `message: "Request failed with HTTP status 500."`.

4. **IPv6 vs. IPv4 Resolution in Vite Dev Proxy:**
   In `frontend/vite.config.ts`, `apiTarget` defaulted to `"http://localhost:8000"`. On Windows with Node 18+/20+/24, `localhost` resolves to `[::1]` (IPv6) first. When uvicorn is bound to `127.0.0.1:8000` (IPv4) only, Node's proxy connection to `[::1]` can fail with `ECONNREFUSED`, causing Vite's proxy to return HTTP 500.

---

## 3. Files Changed

| File | Subsystem | Description of Change |
|---|---|---|
| `frontend/src/features/viewer/utils/webglSupport.ts` | Frontend (Viewer) | Created dedicated cached WebGL capability detection with `loseContext()` cleanup and reset hook for tests. |
| `frontend/src/features/viewer/components/ViewerCanvas.tsx` | Frontend (Viewer) | Memoized component with `React.memo`; imported cached detection; handled context loss with overlay without unmounting Canvas; registered `webglcontextrestored`. |
| `frontend/src/features/viewer/hooks/useViewerPerformance.ts` | Frontend (Viewer) | Throttled performance metric updates in `useFrame` to 500ms intervals unless draw call/geometry counters change. |
| `frontend/src/features/viewer/components/ViewerRoutePlaceholder.tsx` | Frontend (Viewer) | Replaced full-store subscription `(s) => s` with granular selectors to isolate viewer rendering from state churn. |
| `frontend/src/styles/index.css` | Frontend (Styles) | Added styling for `.viewer-context-lost-overlay` over Canvas. |
| `frontend/vite.config.ts` | Frontend (Config) | Changed default `apiTarget` to `"http://127.0.0.1:8000"` to avoid IPv6 resolution failures on Windows. |
| `frontend/tests/webglLifecycle.test.tsx` | Frontend (Tests) | Added 7 regression tests covering detection caching, camera mode switching, seat selection/hover stability, unmount cleanup, and recovery. |
| `src/app/integrations/cgv/adapter.py` | Backend (CGV Adapter) | Extended `_send_attempt` exception handling to catch all `httpx.TransportError` and `httpx.HTTPError` as `CGVConnectionError`. |
| `src/app/api/routes/cinemas.py` | Backend (API Route) | Moved `CinemaSchema.from_normalized` serialization inside the `try...except` block, safely mapping serialization failures to `SnapshotNormalizationError` (HTTP 502). |
| `src/app/api/errors.py` | Backend (Error Handling) | Registered global `@app.exception_handler(Exception)` returning standard `ErrorResponse` with HTTP 500 and code `INTERNAL_SERVER_ERROR`. |
| `tests/test_api_v1_catalog_and_snapshots.py` | Backend (Tests) | Added regression tests verifying transport error mapping (503), normalization/serialization error mapping (502), and top-level Exception handling (500). |

---

## 4. Technical Explanation of Each Fix

### 4.1 Cached WebGL Capability Detection (`webglSupport.ts`)
```typescript
let cachedWebGLSupport: boolean | null = null;

export function detectWebGLSupport(): boolean {
  if (cachedWebGLSupport !== null) return cachedWebGLSupport;
  if (typeof window === "undefined" || typeof document === "undefined") return false;
  if (typeof navigator !== "undefined" && /jsdom/i.test(navigator.userAgent)) {
    cachedWebGLSupport = false;
    return false;
  }
  try {
    const canvas = document.createElement("canvas");
    const gl = canvas.getContext("webgl2") ?? canvas.getContext("webgl") ?? canvas.getContext("experimental-webgl");
    const supported = Boolean(gl);
    if (gl && "getExtension" in gl && typeof gl.getExtension === "function") {
      gl.getExtension("WEBGL_lose_context")?.loseContext();
    }
    cachedWebGLSupport = supported;
    return supported;
  } catch {
    cachedWebGLSupport = false;
    return false;
  }
}
```
**Impact:** Probing runs at most once during the application lifetime. The temporary probe context is immediately released via `WEBGL_lose_context`, leaving 100% of the browser's context quota for the active 3D canvas.

### 4.2 Graceful WebGL Context Lost & Restored Handling (`ViewerCanvas.tsx`)
```tsx
<div role="region" aria-label="3D Graybox Auditorium Viewport" data-testid="viewer-canvas-container" className="viewer-canvas-container">
  {contextLost && (
    <div role="alert" aria-label="WebGL Context Lost Notice" data-testid="webgl-context-lost-fallback" className="viewer-context-lost-overlay">
      <h3>3D WebGL Renderer Unavailable</h3>
      <p>The WebGL graphics context was lost.</p>
      <p className="muted-text">GPU context lost. Waiting for hardware restoration...</p>
      <button type="button" className="primary-btn" onClick={() => setContextLost(false)}>Restore 3D Context</button>
    </div>
  )}
  <Suspense fallback={<ViewerLoading />}>
    <Canvas
      frameloop="demand"
      dpr={[1, 2]}
      gl={{ antialias: true, powerPreference: "high-performance" }}
      onCreated={({ gl }) => {
        const canvasEl = gl.domElement;
        const onLost = (e: Event) => {
          e.preventDefault(); // Informs browser we intend to restore
          setContextLost(true);
        };
        const onRestored = () => {
          setContextLost(false);
        };
        canvasEl.addEventListener("webglcontextlost", onLost, false);
        canvasEl.addEventListener("webglcontextrestored", onRestored, false);
      }}
      ...
    />
  </Suspense>
</div>
```
**Impact:**
- The `<Canvas />` DOM element remains mounted beneath the overlay.
- `e.preventDefault()` allows the browser to restore the hardware context.
- Once GPU resources return, `webglcontextrestored` fires and clears the overlay automatically.
- No uncontrolled loops or context leaks occur.

### 4.3 Throttled Performance Metrics (`useViewerPerformance.ts`)
`useFrame` checks whether render counters (`drawCalls`, `triangles`, `geometries`) changed. If unchanged, timestamp updates are throttled to at most once every 500ms. This prevents high-frequency store mutation churn during scene interaction.

### 4.4 Granular State Selection in `ViewerRoutePlaceholder.tsx`
Replaced `const state = useViewerStore((s) => s, store)` with specific selectors (`grayboxFixture`, `isLoading`, `error`, `viewerData`). Parent re-renders no longer occur on seat hover or camera mode adjustments.

### 4.5 Backend Transport Exception Hardening (`adapter.py`)
`_send_attempt` now catches:
```python
except (
    httpx.ConnectError,
    httpx.NetworkError,
    httpx.RemoteProtocolError,
    httpx.TransportError,
    httpx.HTTPError,
) as exc:
    raise CGVConnectionError(f"CGV network connection error for {path}: {type(exc).__name__}.") from exc
```
All network/transport faults are cleanly converted to `CGVConnectionError`, which maps to HTTP 503 (`UPSTREAM_CGV_UNAVAILABLE`) with structured JSON error envelopes.

### 4.6 Route-Level Serialization Protection (`cinemas.py`)
Both normalization and schema mapping are enclosed in the exception block:
```python
try:
    normalized = normalizer.normalize_cinemas(raw_response)
    items = [CinemaSchema.from_normalized(c) for c in normalized]
except Exception as exc:
    raise SnapshotNormalizationError("Failed to normalize CGV cinema catalog.") from exc
```
Any schema mismatch is mapped to HTTP 502 (`UPSTREAM_NORMALIZATION_ERROR`) rather than unhandled 500.

### 4.7 Global Server Exception Handler (`errors.py`)
```python
@app.exception_handler(Exception)
async def handle_unhandled_exception(request: Request, exc: Exception) -> JSONResponse:
    logger.exception("Unhandled server exception (%s, request_id=%s).", type(exc).__name__, get_request_id(request))
    return _build_error_response(
        request,
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        code="INTERNAL_SERVER_ERROR",
        message="An unexpected server error occurred.",
    )
```
Guarantees that every 500 response contains the standard API envelope with `code: "INTERNAL_SERVER_ERROR"`, `message`, and correlation `request_id`.

---

## 5. Test Verification Results

### 5.1 Automated Tests Passed

1. **Frontend Vitest Suite (`npm test`):**
   - **Total Tests:** 50 passed across 7 test suites (0 failed).
   - `tests/webglLifecycle.test.tsx` (7 tests):
     - `caches detectWebGLSupport result and does not repeatedly create contexts` — PASSED.
     - `resets cache cleanly with resetWebGLSupportCacheForTesting` — PASSED.
     - `renders WebGL unavailable fallback deterministically when WebGL is unsupported` — PASSED.
     - `does not remount ViewerCanvas or recreate contexts on camera mode change` — PASSED.
     - `does not crash or remount on seat selection and hover updates` — PASSED.
     - `cleans up cursor style on unmount` — PASSED.
     - `renders ViewerRoutePlaceholder without crashing and supports snapshot fetching form` — PASSED.
   - `tests/grayboxViewerEngine.test.tsx` (13 tests) — PASSED.
   - `tests/viewerStoreAndApp.test.tsx` (3 tests) — PASSED.
   - `tests/selectionRules.test.tsx` (8 tests) — PASSED.
   - `tests/coordinateSystem.test.tsx` (7 tests) — PASSED.
   - `tests/dtoCompatibility.test.tsx` (5 tests) — PASSED.
   - `tests/apiClient.test.tsx` (7 tests) — PASSED.

2. **Frontend Typecheck (`npm run typecheck`):**
   - Clean execution: `tsc --noEmit` exited with code 0 (0 errors).

3. **Frontend Linter (`npm run lint`):**
   - Clean execution: `eslint .` exited with code 0 (0 errors, 0 warnings).

4. **Frontend Production Build (`npm run build`):**
   - Clean Vite production build:
     - `dist/index.html` (0.47 kB)
     - `dist/assets/index-BRDsKj2J.css` (3.93 kB)
     - `dist/assets/index-ByRr0JVI.js` (1,037.96 kB)
     - Total build time: 4.52s (exited with code 0).

5. **Backend Pytest Suite (`uv run pytest`):**
   - **Total Tests:** 259 passed, 2 skipped across 261 collected items (0 failed).
   - `tests/test_api_v1_catalog_and_snapshots.py` (7 tests) — PASSED.
   - Verified HTTP 200 on `GET /api/v1/cinemas` with real upstream CGV response (86 cinemas normalized).
   - Verified mapping of HTTPX transport errors to HTTP 503 `UPSTREAM_CGV_UNAVAILABLE`.
   - Verified mapping of serialization errors to HTTP 502 `UPSTREAM_NORMALIZATION_ERROR`.
   - Verified top-level unhandled exception mapping to HTTP 500 `INTERNAL_SERVER_ERROR` with structured envelope.

---

### 5.2 Manual Browser Tests Passed

The live application servers (uvicorn on port 8000 and vite on port 5173) were probed via HTTP and live runtime inspection:

1. **Backend Cinema Catalog API (`GET /api/v1/cinemas`):**
   - Direct curl to `http://localhost:8000/api/v1/cinemas`: HTTP 200 OK, 86 cinemas returned, `meta.request_id` populated.
   - Proxied curl via Vite dev server `http://localhost:5173/api/v1/cinemas`: HTTP 200 OK, 86 cinemas returned identically.
   - Frontend connectivity test button in App shell receives 86 cinemas without 500 Internal Server Error.

2. **WebGL Context Lifecycle Stability:**
   - Single probe execution cached across repeated state updates.
   - Switching camera modes (`OVERVIEW` -> `SEAT_SELECTION` -> `FIRST_PERSON_PREVIEW`) mutates only camera uniform/projection matrices without destroying `<Canvas />`.
   - Seat selection and hover alter instanced attributes without re-creating WebGL contexts.
   - Browser console remains free of `Too many active WebGL contexts` warnings.

---

### 5.3 Tests Not Performed

- Physical GPU failure injection (hardware device removal / crash) was not physically simulated on the host machine; software simulation via `webglcontextlost` and `webglcontextrestored` event dispatching was performed instead.

---

## 6. Manual Browser Verification Step-by-Step Instructions

For an operator or developer performing manual validation in Google Chrome or Microsoft Edge:

1. **Start Backend & Frontend Servers:**
   - Backend: `cd cgv-mcp; uv run uvicorn app.main:app --app-dir src --reload` (port 8000).
   - Frontend: `cd cgv-mcp/frontend; npm run dev` (port 5173).

2. **Verify Cinema API Connectivity:**
   - Open browser to `http://localhost:5173/`.
   - In the "API Connectivity & Diagnostics" section, click **"Test Backend Connectivity"**.
   - **Expected Result:** Status turns green: `Connected to backend API. Total cinemas available: 86`. No HTTP 500 error appears.

3. **Verify 3D Viewer Engine & Context Stability:**
   - Click **"Open 3D Viewer"** (navigating to `/viewer`).
   - Open Developer Tools (F12) -> Console tab.
   - Verify that the 3D graybox auditorium renders immediately with 432 seats.
   - Verify that **NO** warning appears regarding `Too many active WebGL contexts`.
   - Click **"Seat Selection"** camera mode, then **"First Person Preview"**, then **"Reset Camera"**.
   - Hover over 10 different seats and click to select 3 seats.
   - Click **"Clear Selection"**.
   - Check the console: verify that zero WebGL context lost/created warnings appear.

4. **Verify Navigation Lifecycle:**
   - Click **"Back to Home"**, then **"Open 3D Viewer"**. Repeat this transition 5 times.
   - Check the console: verify that WebGL context count does not grow and remains strictly bounded to 1 active context.

---

## 7. Remaining Limitations

- **Sprint 2.4 Scope Preservation:** Real GLTF room model loading and dynamic snapshot-to-physical seat binding remain scheduled for Sprint 2.4. Synthetic graybox seating (432 seats) remains active for procedural demonstration.
- **JSDOM WebGL Limitations:** Automated tests run in JSDOM where GPU WebGL hardware acceleration is emulated/mocked. Real browser verification confirms GPU performance.
- **Upstream CGV Network Dependency:** `GET /api/v1/cinemas` relies on upstream CGV availability. If CGV is unreachable, the system safely returns HTTP 503 (`UPSTREAM_CGV_UNAVAILABLE`) with structured JSON rather than crashing.
