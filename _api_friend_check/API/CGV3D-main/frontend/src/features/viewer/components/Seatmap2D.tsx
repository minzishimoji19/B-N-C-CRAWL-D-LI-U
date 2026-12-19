/**
 * Interactive Static 2D Seatmap Component (`Seatmap2D.tsx`).
 *
 * Visualizes `StaticCinemaLayout` rows, aisle gaps, seat numbers, and categories
 * (`Standard`, `VIP`, `Sweetbox`) synchronized bidirectionally with `ViewerStore`.
 *
 * CRITICAL INVARIANT:
 * - Purely reflects static physical layout + user seat selection.
 * - Never displays fake real-time "Sold / Locked" CGV seat statuses.
 */

import React from "react";
import { useViewerStore } from "../hooks/useViewerStore";
import type {
  StaticCinemaLayout,
  StaticSeat,
} from "../layout/staticCinemaLayout";
import { SEAT_CATEGORY_LABELS } from "../selection/userSeatSelection";
import { viewerStore, type ViewerStore } from "../store/viewerStore";

export interface Seatmap2DProps {
  readonly store?: ViewerStore;
  readonly layout?: StaticCinemaLayout;
}

export function Seatmap2D({
  store = viewerStore,
  layout: layoutProp,
}: Seatmap2DProps): React.JSX.Element {
  const storeLayout = useViewerStore((s) => s.staticLayout, store);
  const selectedSeatIds = useViewerStore((s) => s.selectedSeatIds, store);
  const hoveredSeatId = useViewerStore((s) => s.hoveredSeatId, store);
  const selectionSummary = useViewerStore((s) => s.selectionSummary, store);

  const layout = layoutProp ?? storeLayout;

  const handleSeatClick = (seat: StaticSeat) => {
    store.toggleSeat(seat.seatId);
  };

  const handleSeatKeyDown = (e: React.KeyboardEvent, seat: StaticSeat) => {
    if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      handleSeatClick(seat);
    }
  };

  return (
    <section
      role="region"
      aria-label="Sơ đồ ghế phòng chiếu 2D"
      className="seatmap-2d-container card"
      data-testid="seatmap-2d-container"
    >
      <div className="seatmap-2d-header">
        <h3 className="section-title">Sơ Đồ Ghế 2D — {layout.layoutName}</h3>
        <span className="muted-text compact-p">
          Sơ đồ cấu trúc tĩnh ({layout.config.rowCount} hàng &times;{" "}
          {layout.config.seatsPerRow} ghế = {layout.seats.length} vị trí). Nhấp
          vào ghế bất kỳ để chọn hoặc bỏ chọn vị trí mong muốn.
        </span>
      </div>

      {/* Screen Orientation Banner */}
      <div className="seatmap-screen-bar" aria-hidden="true">
        <div className="seatmap-screen-curve" />
        <span className="seatmap-screen-label">
          MÀN HÌNH CHIẾU / CINEMA SCREEN
        </span>
      </div>

      {/* Interactive Static Seating Grid */}
      <div
        className="seatmap-grid-viewport"
        data-testid="seatmap-grid-viewport"
      >
        <div className="seatmap-rows-stack">
          {layout.rows.map((row) => (
            <div
              key={`row-${row.rowLabel}-${row.rowIndex}`}
              className="seatmap-row"
              data-testid={`seatmap-row-${row.rowLabel}`}
            >
              <span className="seatmap-row-label" aria-hidden="true">
                {row.rowLabel}
              </span>

              <div className="seatmap-positions-row">
                {row.positions.map((pos) => {
                  if (pos.kind === "AISLE_GAP") {
                    return (
                      <div
                        key={pos.key}
                        className="seatmap-placeholder-gap"
                        aria-hidden="true"
                        data-testid="seatmap-aisle-gap"
                      />
                    );
                  }

                  const { seat } = pos;
                  const isSelected = selectedSeatIds.has(seat.seatId);
                  const isHovered = hoveredSeatId === seat.seatId;

                  let seatClass = "seatmap-seat";
                  if (isSelected) {
                    seatClass += " seat-selected";
                  } else if (seat.seatType === "SWEETBOX") {
                    seatClass += " seat-sweetbox";
                  } else if (seat.seatType === "VIP") {
                    seatClass += " seat-vip";
                  } else {
                    seatClass += " seat-standard";
                  }

                  if (isHovered) {
                    seatClass += " seat-hovered";
                  }

                  const categoryLabel = SEAT_CATEGORY_LABELS[seat.seatType];
                  const coupleHint = seat.coupleGroup
                    ? ` - Cụm ghế đôi ${seat.coupleGroup}`
                    : "";
                  const tooltip = `Ghế ${seat.displayLabel} (${categoryLabel}${coupleHint})`;

                  return (
                    <button
                      key={`seat-${seat.seatId}`}
                      type="button"
                      className={seatClass}
                      aria-pressed={isSelected}
                      aria-label={`Ghế ${seat.displayLabel}, loại ${categoryLabel}${isSelected ? ", đang chọn" : ""}`}
                      title={tooltip}
                      data-testid={`seat-2d-${seat.seatId}`}
                      data-seat-id={seat.seatId}
                      data-seat-type={seat.seatType}
                      onClick={() => handleSeatClick(seat)}
                      onKeyDown={(e) => handleSeatKeyDown(e, seat)}
                      onMouseEnter={() => store.setHoveredSeat(seat.seatId)}
                      onMouseLeave={() => store.setHoveredSeat(null)}
                    >
                      <span className="seat-num">
                        {String(seat.seatNumber).padStart(2, "0")}
                      </span>
                    </button>
                  );
                })}
              </div>

              <span className="seatmap-row-label" aria-hidden="true">
                {row.rowLabel}
              </span>
            </div>
          ))}
        </div>
      </div>

      {/* Category & Selection Legend (No Sold/Unavailable real-time state!) */}
      <div className="seatmap-legend" aria-label="Chú giải loại ghế">
        <div className="legend-item">
          <span className="legend-swatch swatch-standard" />
          <span>Ghế Standard</span>
        </div>
        <div className="legend-item">
          <span className="legend-swatch swatch-vip" />
          <span>Ghế VIP</span>
        </div>
        <div className="legend-item">
          <span className="legend-swatch swatch-sweetbox" />
          <span>Ghế đôi Sweetbox</span>
        </div>
        <div className="legend-item">
          <span className="legend-swatch swatch-selected" />
          <span>Ghế bạn đang chọn</span>
        </div>
      </div>

      {/* Selection Summary Footer */}
      <div
        className="seatmap-summary-bar"
        data-testid="seatmap-selection-summary"
      >
        <div className="summary-col">
          <span className="muted-text">Tổng số ghế đang chọn:</span>
          <strong data-testid="summary-selected-count">
            {selectionSummary.selectedSeatCount} ghế
          </strong>
          {selectionSummary.selectedLabels.length > 0 && (
            <span
              className="code-pill compact"
              data-testid="summary-selected-identities"
            >
              {selectionSummary.selectedLabels.join(", ")}
            </span>
          )}
        </div>

        {selectionSummary.selectedSeatCount > 0 && (
          <div className="summary-col">
            <span className="muted-text">Phân loại:</span>
            <span>
              {[
                selectionSummary.countsByType.STANDARD > 0
                  ? `${selectionSummary.countsByType.STANDARD} Standard`
                  : null,
                selectionSummary.countsByType.VIP > 0
                  ? `${selectionSummary.countsByType.VIP} VIP`
                  : null,
                selectionSummary.countsByType.SWEETBOX > 0
                  ? `${selectionSummary.countsByType.SWEETBOX} Sweetbox`
                  : null,
              ]
                .filter(Boolean)
                .join(" • ")}
            </span>
          </div>
        )}

        {selectionSummary.selectedSeatCount > 0 && (
          <button
            type="button"
            className="secondary-btn compact-btn"
            data-testid="seatmap-clear-selection-btn"
            onClick={() => store.clearSelection()}
          >
            Bỏ chọn tất cả
          </button>
        )}
      </div>
    </section>
  );
}
