/**
 * Performance diagnostics hook for the R3F 3D Viewer Engine.
 * Collects actual WebGLRenderer statistics (`gl.info.render.calls`, `triangles`, `geometries`)
 * and rendered synthetic seat/batch counts without fabricating benchmarks.
 *
 * Throttles frame metrics updates to prevent high-frequency store mutation loops and
 * context instability during demand-mode rendering.
 */

import { useEffect, useRef } from "react";
import { useFrame, useThree } from "@react-three/fiber";
import { viewerStore } from "../store/viewerStore";

export interface ViewerPerformanceMetrics {
  readonly drawCalls: number;
  readonly triangles: number;
  readonly geometries: number;
  readonly renderedSeatCount: number;
  readonly instancedBatchCount: number;
  readonly lastFrameTimeMs: number | null;
}

export const INITIAL_VIEWER_PERFORMANCE_METRICS: ViewerPerformanceMetrics = {
  drawCalls: 0,
  triangles: 0,
  geometries: 0,
  renderedSeatCount: 432,
  instancedBatchCount: 2,
  lastFrameTimeMs: null,
} as const;

/**
 * R3F scene probe component that records renderer statistics after each rendered frame.
 */
export function ViewerPerformanceProbe({
  renderedSeatCount,
  instancedBatchCount = 2,
}: {
  readonly renderedSeatCount: number;
  readonly instancedBatchCount?: number;
}): null {
  const gl = useThree((s) => s.gl);
  const lastUpdateRef = useRef<number>(0);

  useEffect(() => {
    viewerStore.updatePerformanceMetrics({
      drawCalls: gl.info.render.calls,
      triangles: gl.info.render.triangles,
      geometries: gl.info.memory.geometries,
      renderedSeatCount,
      instancedBatchCount,
      lastFrameTimeMs: null,
    });
  }, [gl, renderedSeatCount, instancedBatchCount]);

  useFrame((_state, deltaSeconds) => {
    const now = typeof performance !== "undefined" ? performance.now() : Date.now();
    const calls = gl.info.render.calls;
    const triangles = gl.info.render.triangles;
    const geometries = gl.info.memory.geometries;
    const prev = viewerStore.getState().performanceMetrics;

    const countersChanged =
      prev.drawCalls !== calls ||
      prev.triangles !== triangles ||
      prev.geometries !== geometries ||
      prev.renderedSeatCount !== renderedSeatCount ||
      prev.instancedBatchCount !== instancedBatchCount;

    // Throttle frame time updates to at most once every 500ms unless render counters changed
    if (countersChanged || now - lastUpdateRef.current >= 500) {
      lastUpdateRef.current = now;
      const frameMs =
        Number.isFinite(deltaSeconds) && deltaSeconds > 0
          ? Number((deltaSeconds * 1000).toFixed(2))
          : null;

      viewerStore.updatePerformanceMetrics({
        drawCalls: calls,
        triangles,
        geometries,
        renderedSeatCount,
        instancedBatchCount,
        lastFrameTimeMs: frameMs,
      });
    }
  });

  return null;
}
