import React, { useEffect, useState } from "react";
import { useViewerStore } from "../hooks/useViewerStore";
import { viewerStore, type ViewerStore } from "../store/viewerStore";
import { ViewerCanvas } from "./ViewerCanvas";
import { ViewerStats } from "./ViewerStats";
import { ViewerToolbar } from "./ViewerToolbar";

export type DisplayViewMode = "3D" | "2D" | "COMBINED";

export interface ViewerRoutePlaceholderProps {
  readonly onBackHome: () => void;
  readonly store?: ViewerStore;
  readonly webglSupportedOverride?: boolean | undefined;
}

export function ViewerRoutePlaceholder({
  onBackHome,
  store = viewerStore,
  webglSupportedOverride,
}: ViewerRoutePlaceholderProps): React.JSX.Element {
  const [displayMode, setDisplayMode] = useState<DisplayViewMode>("3D");
  const grayboxFixture = useViewerStore((s) => s.grayboxFixture, store);

  useEffect(() => {
    store.setViewerMode("GRAYBOX_SANDBOX");
    return () => {
      store.setViewerMode("STATIC_LAYOUT");
    };
  }, [store]);

  return (
    <div className="viewer-page-stack" data-testid="engineering-sandbox-page">
      <div
        className="view-mode-bar card"
        role="toolbar"
        aria-label="View Mode Switcher"
      >
        <span className="toolbar-label">Sandbox Mode:</span>
        <button
          type="button"
          aria-pressed={displayMode === "3D"}
          className={displayMode === "3D" ? "nav-btn active" : "nav-btn"}
          onClick={() => setDisplayMode("3D")}
        >
          3D Auditorium View
        </button>
      </div>

      <section aria-labelledby="viewer-engine-heading" className="card">
        <div className="card-header">
          <div>
            <h2 id="viewer-engine-heading" className="section-title">
              3D Cinema Auditorium Viewer (Procedural Graybox Engine)
            </h2>
            <p className="muted-text compact-p">
              Interactive procedural auditorium with{" "}
              {grayboxFixture.seats.length} instanced seats in MODEL_LOCAL
              meters (+Y up, -Z forward toward screen).
            </p>
          </div>
          <button
            type="button"
            className="secondary-btn"
            onClick={onBackHome}
          >
            Back to Home
          </button>
        </div>

        <ViewerToolbar store={store} />
        <ViewerCanvas
          store={store}
          webglSupportedOverride={webglSupportedOverride}
        />
        <ViewerStats store={store} />
      </section>
    </div>
  );
}
