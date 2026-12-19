/**
 * Responsive 3D Auditorium Canvas Container (`ViewerCanvas`).
 *
 * - Renders the active `StaticCinemaLayout` (or isolated `grayboxFixture` in sandbox mode)
 *   with interactive 3D instanced seats and orbit camera controls.
 * - Detects WebGL availability and renders a graceful fallback when WebGL is unavailable.
 * - Handles WebGL context loss/restoration without unmounting the Canvas.
 * - Uses `frameloop="demand"` for minimal idle GPU/CPU usage.
 */

import React, { Suspense, useEffect, useMemo, useState } from "react";
import { Canvas } from "@react-three/fiber";
import { CameraController } from "../camera/CameraController";
import { ViewerPerformanceProbe } from "../hooks/useViewerPerformance";
import { useViewerStore } from "../hooks/useViewerStore";
import { GrayboxRoom } from "../scene/GrayboxRoom";
import { GlbRoomScene } from "../scene/GlbRoom";
import { RoomSceneRoot } from "../scene/RoomSceneRoot";
import { SceneEnvironment } from "../scene/SceneEnvironment";
import { SeatRenderer } from "../seats/SeatRenderer";
import { viewerStore, type ViewerStore } from "../store/viewerStore";
import { detectWebGLSupport } from "../utils/webglSupport";
import { ViewerErrorBoundary } from "./ViewerErrorBoundary";
import { ViewerLoading } from "./ViewerLoading";
import {
  getDevelopmentRoomAsset,
  resolveRoomAssetUrl,
  type RoomAssetContract,
} from "../assets/roomAsset";

export interface ViewerCanvasProps {
  readonly store?: ViewerStore;
  readonly webglSupportedOverride?: boolean | undefined;
  /** Optional published asset from the legacy viewer response contract. */
  readonly roomAsset?: RoomAssetContract | null | undefined;
}

function ViewerCanvasComponent({
  store = viewerStore,
  webglSupportedOverride,
  roomAsset,
}: ViewerCanvasProps): React.JSX.Element {
  const viewerMode = useViewerStore((s) => s.viewerMode, store);
  const staticLayout = useViewerStore((s) => s.staticLayout, store);
  const grayboxFixture = useViewerStore((s) => s.grayboxFixture, store);
  const [contextLost, setContextLost] = useState(false);
  const [roomAssetFailed, setRoomAssetFailed] = useState(false);
  const [roomAssetRetry, setRoomAssetRetry] = useState(0);
  const effectiveRoomAsset = useMemo(() => {
    const selectedAsset = roomAsset === undefined ? getDevelopmentRoomAsset() : roomAsset;
    return selectedAsset ? resolveRoomAssetUrl(selectedAsset) : null;
  }, [roomAsset]);

  const activeShell =
    viewerMode === "GRAYBOX_SANDBOX" ? grayboxFixture : staticLayout;
  const activeSeatCount =
    viewerMode === "GRAYBOX_SANDBOX"
      ? grayboxFixture.seats.length
      : staticLayout.seats.length;

  const isWebglAvailable = useMemo(() => {
    return webglSupportedOverride !== undefined
      ? webglSupportedOverride
      : detectWebGLSupport();
  }, [webglSupportedOverride]);

  useEffect(() => {
    setRoomAssetFailed(false);
  }, [effectiveRoomAsset?.versionId, effectiveRoomAsset?.sha256]);

  useEffect(() => {
    return () => {
      if (typeof document !== "undefined") {
        document.body.style.cursor = "auto";
      }
    };
  }, []);

  if (!isWebglAvailable) {
    return (
      <div
        role="region"
        aria-label="3D Auditorium Fallback"
        data-testid="webgl-unavailable-fallback"
        className="viewer-canvas-container viewer-fallback-box"
      >
        <h3>3D WebGL Renderer Unavailable</h3>
        <p>
          WebGL hardware acceleration is not available in this browser
          environment.
        </p>
        <p className="muted-text">
          Sơ đồ phòng chiếu tĩnh đã sẵn sàng ({activeSeatCount} ghế trên{" "}
          {activeShell.config.rowCount} hàng). Bạn vẫn có thể chọn và bỏ chọn
          ghế trực tiếp trên sơ đồ 2D bên dưới.
        </p>
      </div>
    );
  }

  return (
    <ViewerErrorBoundary onReset={() => store.resetCamera()}>
      <div
        role="region"
        aria-label="3D Cinema Auditorium Viewport"
        data-testid="viewer-canvas-container"
        className="viewer-canvas-container"
      >
        {contextLost && (
          <div
            role="alert"
            aria-label="WebGL Context Lost Notice"
            data-testid="webgl-context-lost-fallback"
            className="viewer-context-lost-overlay"
          >
            <h3>3D WebGL Renderer Unavailable</h3>
            <p>The WebGL graphics context was lost.</p>
            <p className="muted-text">
              GPU context lost. Waiting for hardware restoration...
            </p>
            <button
              type="button"
              className="primary-btn"
              onClick={() => setContextLost(false)}
            >
              Restore 3D Context
            </button>
          </div>
        )}
        {effectiveRoomAsset && roomAssetFailed && (
          <div
            role="alert"
            className="viewer-context-lost-overlay"
            data-testid="glb-load-error"
          >
            <h3>Không thể tải mô hình phòng chiếu 3D</h3>
            <p className="muted-text">
              Đang sử dụng mô hình dự phòng. Bạn vẫn có thể chọn ghế trên sơ đồ
              2D.
            </p>
            <button
              type="button"
              className="primary-btn"
              onClick={() => {
                setRoomAssetFailed(false);
                setRoomAssetRetry((value) => value + 1);
              }}
            >
              Thử tải lại mô hình 3D
            </button>
          </div>
        )}
        <Suspense fallback={<ViewerLoading />}>
          <Canvas
            frameloop="demand"
            dpr={[1, 2]}
            gl={{
              antialias: true,
              powerPreference: "high-performance",
            }}
            onCreated={({ gl }) => {
              const canvasEl = gl.domElement;
              const onLost = (e: Event) => {
                e.preventDefault();
                setContextLost(true);
              };
              const onRestored = () => {
                setContextLost(false);
              };
              canvasEl.addEventListener("webglcontextlost", onLost, false);
              canvasEl.addEventListener(
                "webglcontextrestored",
                onRestored,
                false,
              );
            }}
            onPointerMissed={() => {
              if (viewerMode === "GRAYBOX_SANDBOX") {
                store.setHoveredSyntheticSeat(null);
              } else {
                store.setHoveredSeat(null);
              }
            }}
          >
            <SceneEnvironment bounds={activeShell.bounds} />
            <CameraController store={store} />
            <RoomSceneRoot>
              {effectiveRoomAsset ? (
                <GlbRoomScene
                  key={`${effectiveRoomAsset.versionId}:${effectiveRoomAsset.sha256 ?? "no-sha256"}:${roomAssetRetry}`}
                  asset={effectiveRoomAsset}
                  fallback={<GrayboxRoom fixture={activeShell} />}
                  onError={() => setRoomAssetFailed(true)}
                />
              ) : (
                <GrayboxRoom fixture={activeShell} />
              )}
              <SeatRenderer store={store} />
            </RoomSceneRoot>
            <ViewerPerformanceProbe
              renderedSeatCount={activeSeatCount}
              instancedBatchCount={viewerMode === "GRAYBOX_SANDBOX" ? 2 : new Set(staticLayout.seats.map(seat => seat.seatType)).size * 2}
            />
          </Canvas>
        </Suspense>
      </div>
    </ViewerErrorBoundary>
  );
}

export const ViewerCanvas = React.memo(ViewerCanvasComponent);
