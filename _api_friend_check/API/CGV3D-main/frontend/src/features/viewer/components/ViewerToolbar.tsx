/**
 * Keyboard-accessible HTML toolbar located strictly outside the Three.js `<Canvas>`.
 *
 * Provides:
 * - Camera mode controls: `Overview`, `Seat Selection`, `First Person Preview`
 * - `Reset Camera`
 * - Diagnostics toggle
 * - Selected seat count & seat labels
 * - Clear selection button
 */

import React from "react";
import { ALL_CAMERA_MODES, type CameraMode } from "../camera/cameraTypes";
import { useViewerStore } from "../hooks/useViewerStore";
import { viewerStore, type ViewerStore } from "../store/viewerStore";

export interface ViewerToolbarProps {
  readonly store?: ViewerStore;
}

const CAMERA_MODE_LABELS: Readonly<
  Record<CameraMode, { readonly label: string; readonly description: string }>
> = {
  REAR_CENTER: { label: "Rear Center", description: "Góc nhìn từ giữa hàng ghế cuối về màn hình" },
  FRONT_CENTER: { label: "Front Center", description: "Quan sát các hàng ghế từ phía màn hình" },
  SIDE_VIEW: { label: "Side View", description: "Góc nhìn ngang các bậc ghế" },
  OVERVIEW: {
    label: "Overview",
    description: "Toàn cảnh phòng chiếu và màn hình",
  },
  SEAT_SELECTION: {
    label: "Seat Selection",
    description: "Góc nhìn từ trên cao thuận tiện chọn ghế",
  },
  FIRST_PERSON_PREVIEW: {
    label: "First Person Preview",
    description: "Góc nhìn mô phỏng tầm mắt từ ghế đang chọn hướng về màn hình",
  },
};

export function ViewerToolbar({
  store = viewerStore,
}: ViewerToolbarProps): React.JSX.Element {
  const viewerMode = useViewerStore((s) => s.viewerMode, store);
  const cameraMode = useViewerStore((s) => s.cameraMode, store);
  const showStats = useViewerStore((s) => s.showPerformanceStats, store);

  // Static layout selection (primary customer flow)
  const selectionSummary = useViewerStore((s) => s.selectionSummary, store);
  const hoveredSeatId = useViewerStore((s) => s.hoveredSeatId, store);

  // Graybox sandbox selection (engineering tests)
  const selectedSyntheticIds = useViewerStore(
    (s) => s.selectedSyntheticSeatIds,
    store,
  );
  const hoveredSyntheticId = useViewerStore(
    (s) => s.hoveredSyntheticSeatId,
    store,
  );

  const isSandbox = viewerMode === "GRAYBOX_SANDBOX";
  const selectedSyntheticArray = Array.from(selectedSyntheticIds);

  const activeHoverId = isSandbox ? hoveredSyntheticId : hoveredSeatId;
  const activeCount = isSandbox
    ? selectedSyntheticArray.length
    : selectionSummary.selectedSeatCount;
  const activeLabels = isSandbox
    ? selectedSyntheticArray
    : selectionSummary.selectedLabels;

  return (
    <div
      role="toolbar"
      aria-label="3D Viewer Camera and Selection Controls"
      className="viewer-toolbar"
    >
      <div className="toolbar-group">
        <span className="toolbar-label">Góc nhìn Camera:</span>
        {ALL_CAMERA_MODES.map((mode) => {
          const isActive = cameraMode === mode;
          return (
            <button
              key={mode}
              type="button"
              aria-pressed={isActive}
              title={CAMERA_MODE_LABELS[mode].description}
              className={isActive ? "nav-btn active" : "nav-btn"}
              onClick={() => store.setCameraMode(mode)}
            >
              {CAMERA_MODE_LABELS[mode].label}
            </button>
          );
        })}

        <button
          type="button"
          className="secondary-btn"
          onClick={() => store.resetCamera()}
        >
          Reset Camera
        </button>

        <button
          type="button"
          aria-pressed={showStats}
          className="secondary-btn"
          onClick={() => store.setShowPerformanceStats(!showStats)}
        >
          {showStats ? "Hide Diagnostics" : "Show Diagnostics"}
        </button>
      </div>

      <div className="toolbar-summary" aria-live="polite">
        <div className="summary-item">
          <strong>Ghế đang trỏ:</strong>{" "}
          <span className="code-pill">{activeHoverId ?? "Chưa trỏ"}</span>
        </div>

        <div className="summary-item">
          <strong>Số ghế đã chọn:</strong>{" "}
          <span
            data-testid={
              isSandbox
                ? "selected-synthetic-seat-count"
                : "toolbar-selected-seat-count"
            }
            className="code-pill"
          >
            {activeCount}
          </span>
        </div>

        <div className="summary-item">
          <strong>Ghế đang chọn:</strong>{" "}
          <span
            data-testid={
              isSandbox
                ? "selected-synthetic-seat-ids"
                : "toolbar-selected-seat-ids"
            }
            className="code-pill"
          >
            {activeLabels.length > 0 ? activeLabels.join(", ") : "Chưa chọn"}
          </span>
        </div>

        {activeCount > 0 && (
          <button
            type="button"
            className="secondary-btn"
            onClick={() =>
              isSandbox ? store.clearSyntheticSelection() : store.clearSelection()
            }
          >
            Bỏ chọn tất cả
          </button>
        )}
      </div>
    </div>
  );
}
