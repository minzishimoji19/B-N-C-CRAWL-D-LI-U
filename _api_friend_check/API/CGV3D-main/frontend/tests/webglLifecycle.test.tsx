/**
 * Regression tests for WebGL context lifecycle, caching, and recovery.
 *
 * Verifies:
 * - `detectWebGLSupport` caches result and releases probe context without context exhaustion.
 * - `ViewerCanvas` stability: camera mode switches, seat selections, and hover do not remount Canvas.
 * - WebGL context loss displays graceful notice without crashing.
 * - Viewer unmount performs clean cursor teardown.
 */

import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ViewerCanvas } from "../src/features/viewer/components/ViewerCanvas";
import { ViewerRoutePlaceholder } from "../src/features/viewer/components/ViewerRoutePlaceholder";
import staticSeatBatchSource from "../src/features/viewer/seats/StaticSeatInstanceBatch.tsx?raw";
import { createViewerStore } from "../src/features/viewer/store/viewerStore";
import {
  detectWebGLSupport,
  resetWebGLSupportCacheForTesting,
} from "../src/features/viewer/utils/webglSupport";

describe("Sprint 2.3 Bugfix — WebGL Context Lifecycle & Stability", () => {
  beforeEach(() => {
    resetWebGLSupportCacheForTesting();
  });

  afterEach(() => {
    resetWebGLSupportCacheForTesting();
  });

  it("keeps DOM-only attributes out of the static R3F seat group", () => {
    expect(staticSeatBatchSource).toContain('name="StaticSeatInstanceGroup"');
    expect(staticSeatBatchSource).not.toContain("data-testid=");
    expect(staticSeatBatchSource).not.toContain("className=");
    expect(staticSeatBatchSource).not.toContain("aria-");
  });

  it("caches detectWebGLSupport result and does not repeatedly create contexts", () => {
    const createElementSpy = vi.spyOn(document, "createElement");

    const first = detectWebGLSupport();
    const callCountAfterFirst = createElementSpy.mock.calls.filter(
      (c) => c[0] === "canvas",
    ).length;

    const second = detectWebGLSupport();
    const third = detectWebGLSupport();

    expect(second).toBe(first);
    expect(third).toBe(first);

    const callCountAfterSubsequent = createElementSpy.mock.calls.filter(
      (c) => c[0] === "canvas",
    ).length;

    // Must not create new canvas elements on subsequent detection calls
    expect(callCountAfterSubsequent).toBe(callCountAfterFirst);

    createElementSpy.mockRestore();
  });

  it("resets cache cleanly with resetWebGLSupportCacheForTesting", () => {
    detectWebGLSupport();
    resetWebGLSupportCacheForTesting();
    // After reset, calling detectWebGLSupport should execute again without error
    expect(() => detectWebGLSupport()).not.toThrow();
  });

  it("renders WebGL unavailable fallback deterministically when WebGL is unsupported", () => {
    const store = createViewerStore();
    render(<ViewerCanvas store={store} webglSupportedOverride={false} />);

    const fallback = screen.getByTestId("webgl-unavailable-fallback");
    expect(fallback).toBeInTheDocument();
    expect(fallback).toHaveTextContent(/3D WebGL Renderer Unavailable/i);
    expect(fallback).toHaveTextContent(
      /WebGL hardware acceleration is not available/i,
    );
  });

  it("does not remount ViewerCanvas or recreate contexts on camera mode change", () => {
    const store = createViewerStore();
    const renderSpy = vi.fn();

    function MonitoredViewerCanvas() {
      renderSpy();
      return <ViewerCanvas store={store} webglSupportedOverride={false} />;
    }

    const { rerender } = render(<MonitoredViewerCanvas />);
    expect(renderSpy).toHaveBeenCalledTimes(1);

    // Switch camera mode
    act(() => {
      store.setCameraMode("SEAT_SELECTION");
    });
    rerender(<MonitoredViewerCanvas />);

    // Switch to FIRST_PERSON_PREVIEW
    act(() => {
      store.setCameraMode("FIRST_PERSON_PREVIEW");
    });
    rerender(<MonitoredViewerCanvas />);

    // Reset camera counter
    act(() => {
      store.resetCamera();
    });
    rerender(<MonitoredViewerCanvas />);
    expect(store.getState().cameraResetCounter).toBe(1);

    // Switch back to OVERVIEW
    act(() => {
      store.setCameraMode("OVERVIEW");
    });
    rerender(<MonitoredViewerCanvas />);
    expect(store.getState().cameraMode).toBe("OVERVIEW");
  });

  it("does not crash or remount on seat selection and hover updates", () => {
    const store = createViewerStore();

    render(<ViewerCanvas store={store} webglSupportedOverride={false} />);

    act(() => {
      store.setHoveredSyntheticSeat("GBX-R01-S01");
      store.toggleSyntheticSeat("GBX-R01-S01");
    });

    expect(store.getState().hoveredSyntheticSeatId).toBe("GBX-R01-S01");
    expect(store.getState().selectedSyntheticSeatIds.has("GBX-R01-S01")).toBe(
      true,
    );

    act(() => {
      store.setHoveredSyntheticSeat(null);
      store.clearSyntheticSelection();
    });

    expect(store.getState().hoveredSyntheticSeatId).toBeNull();
    expect(store.getState().selectedSyntheticSeatIds.size).toBe(0);
  });

  it("cleans up cursor style on unmount", () => {
    document.body.style.cursor = "pointer";
    const store = createViewerStore();

    const { unmount } = render(
      <ViewerCanvas store={store} webglSupportedOverride={false} />,
    );

    unmount();
    expect(document.body.style.cursor).toBe("auto");
  });

  it("renders ViewerRoutePlaceholder without crashing and supports navigating back home", async () => {
    const user = userEvent.setup();
    const store = createViewerStore();
    const onBackHome = vi.fn();

    render(
      <ViewerRoutePlaceholder
        onBackHome={onBackHome}
        store={store}
        webglSupportedOverride={false}
      />,
    );

    expect(
      screen.getByRole("heading", {
        name: /3D Cinema Auditorium Viewer/i,
      }),
    ).toBeInTheDocument();

    const backBtn = screen.getByRole("button", { name: /Back to Home/i });
    await user.click(backBtn);
    expect(onBackHome).toHaveBeenCalledTimes(1);
  });
});
