/**
 * Diagnostic overlay showing actual renderer and scene metrics (`ViewerStats.tsx`):
 * - Rendered seat count (Static Cinema Layout vs. Graybox Engine Sandbox)
 * - InstancedMesh batch count
 * - WebGLRenderer draw calls, triangles, and geometries
 * - Coordinate space verification badge (`MODEL_LOCAL`, `+Y` up, `-Z` forward, `METERS`)
 */

import React from "react";
import { useViewerStore } from "../hooks/useViewerStore";
import { ROOM_SCENE_ROOT_TRANSFORM } from "../scene/RoomSceneRoot";
import { viewerStore, type ViewerStore } from "../store/viewerStore";

export interface ViewerStatsProps {
  readonly store?: ViewerStore;
}

export function ViewerStats({
  store = viewerStore,
}: ViewerStatsProps): React.JSX.Element | null {
  const showStats = useViewerStore((s) => s.showPerformanceStats, store);
  const metrics = useViewerStore((s) => s.performanceMetrics, store);
  const cameraMode = useViewerStore((s) => s.cameraMode, store);
  const viewerMode = useViewerStore((s) => s.viewerMode, store);
  const staticLayout = useViewerStore((s) => s.staticLayout, store);

  if (!showStats) {
    return null;
  }

  const isSandbox = viewerMode === "GRAYBOX_SANDBOX";

  return (
    <aside
      aria-label="3D Viewer Engine Diagnostics"
      className="viewer-stats-bar"
    >
      <span>
        <strong>Seats:</strong>{" "}
        {isSandbox
          ? `${metrics.renderedSeatCount} (Synthetic Graybox)`
          : `${staticLayout.seats.length} (${staticLayout.layoutId})`}
      </span>
      <span>
        <strong>Instanced Batches:</strong> {metrics.instancedBatchCount}
      </span>
      <span>
        <strong>Draw Calls:</strong> {metrics.drawCalls}
      </span>
      <span>
        <strong>Triangles:</strong> {metrics.triangles}
      </span>
      <span>
        <strong>Geometries:</strong> {metrics.geometries}
      </span>
      <span>
        <strong>Camera:</strong> {cameraMode}
      </span>
      <span>
        <strong>Root Transform:</strong> pos [
        {ROOM_SCENE_ROOT_TRANSFORM.position.join(",")}] / scale [
        {ROOM_SCENE_ROOT_TRANSFORM.scale.join(",")}] (MODEL_LOCAL, +Y up, -Z
        fwd)
      </span>
    </aside>
  );
}
