import React from "react";
import { useViewerStore } from "../hooks/useViewerStore";
import { SEAT_CATEGORY_LABELS } from "../selection/userSeatSelection";
import {
  viewerStore,
  type ViewerStore,
  type ViewerViewMode,
} from "../store/viewerStore";
import { Seatmap2D } from "./Seatmap2D";
import { ViewerCanvas } from "./ViewerCanvas";
import { ViewerStats } from "./ViewerStats";
import { ViewerToolbar } from "./ViewerToolbar";

export interface SelectedScreeningContext {
  readonly cinemaId: string;
  readonly cinemaName: string;
  readonly cinemaAddress?: string | null | undefined;
  readonly movieId?: string | null | undefined;
  readonly movieTitle: string;
  readonly showDate: string;
  readonly showTime: string;
  readonly endTime?: string | null | undefined;
  readonly roomName?: string | null | undefined;
  readonly formatName?: string | null | undefined;
}

export interface StaticSeatSelectionPageProps {
  readonly screening: SelectedScreeningContext | null;
  readonly onBackToShowtimes: () => void;
  readonly onContinueToConfirm: () => void;
  readonly store?: ViewerStore;
  readonly webglSupportedOverride?: boolean | undefined;
}

export function StaticSeatSelectionPage({
  screening,
  onBackToShowtimes,
  onContinueToConfirm,
  store = viewerStore,
  webglSupportedOverride,
}: StaticSeatSelectionPageProps): React.JSX.Element {
  const staticLayout = useViewerStore((s) => s.staticLayout, store);
  const selectionSummary = useViewerStore((s) => s.selectionSummary, store);
  const activeViewMode = useViewerStore((s) => s.activeViewMode, store);
  const showStats = useViewerStore((s) => s.showPerformanceStats, store);

  if (!screening) {
    return (
      <section
        role="alert"
        className="card status-box empty-box"
        data-testid="missing-screening-context"
      >
        <div className="error-detail-stack">
          <h2 className="section-title">Chưa chọn suất chiếu</h2>
          <p className="compact-p">
            Vui lòng chọn rạp, phim và suất chiếu trước khi mở phòng chiếu 3D và
            chọn vị trí ghế.
          </p>
          <div className="action-row">
            <button
              type="button"
              className="primary-btn"
              onClick={onBackToShowtimes}
            >
              &larr; Quay lại chọn suất chiếu
            </button>
          </div>
        </div>
      </section>
    );
  }

  const handleSetViewMode = (mode: ViewerViewMode) => {
    store.setActiveViewMode(mode);
  };

  return (
    <div className="viewer-page-stack" data-testid="static-seat-selection-page">
      {/* Step 4 Header */}
      <section
        aria-labelledby="step4-seat-heading"
        className="card selection-stepper-card"
      >
        <div className="card-header">
          <div>
            <span className="step-kicker">Bước 4 / 6</span>
            <h2 id="step4-seat-heading" className="section-title">
              Phòng Chiếu 3D &amp; Chọn Vị Trí Ghế Mong Muốn
            </h2>
            <p className="muted-text compact-p">
              <strong>{screening.movieTitle}</strong> &bull;{" "}
              <strong>{screening.cinemaName}</strong> &bull; Ngày{" "}
              <strong>{screening.showDate}</strong> &bull; Giờ{" "}
              <strong>
                {screening.showTime}
                {screening.endTime ? ` – ${screening.endTime}` : ""}
              </strong>
              {screening.roomName ? (
                <>
                  {" "}
                  &bull; Phòng <strong>{screening.roomName}</strong>
                </>
              ) : null}
              {screening.formatName ? ` (${screening.formatName})` : ""}
            </p>
          </div>
          <div className="pill-row">
            <button
              type="button"
              className="secondary-btn"
              data-testid="back-to-showtimes-btn"
              onClick={onBackToShowtimes}
            >
              &larr; Đổi suất chiếu
            </button>
            <button
              type="button"
              className="primary-btn"
              data-testid="proceed-to-confirm-btn"
              disabled={selectionSummary.selectedSeatCount === 0}
              onClick={onContinueToConfirm}
            >
              Xác nhận ghế đã chọn ({selectionSummary.selectedSeatCount}) &rarr;
            </button>
          </div>
        </div>
      </section>

      {/* Mandatory Static Seat Preference Disclaimer */}
      <div
        role="note"
        aria-label="Lưu ý về sơ đồ ghế tĩnh"
        className="priority-seat-notice"
        data-testid="static-seat-priority-notice"
      >
        <strong>Lưu ý quan trọng:</strong> Vị trí ghế bạn chọn là yêu cầu ưu
        tiên. Tình trạng ghế thực tế sẽ được người cung cấp vé kiểm tra và xác
        nhận. Việc chọn ghế trên website không đồng nghĩa với việc ghế đã được
        giữ chỗ hoặc xác nhận đặt thành công.
      </div>

      {/* View Mode Switcher */}
      <div
        className="view-mode-bar card"
        role="toolbar"
        aria-label="Chế độ hiển thị phòng chiếu"
      >
        <span className="toolbar-label">Chế độ quan sát:</span>
        <button
          type="button"
          aria-pressed={activeViewMode === "COMBINED"}
          className={
            activeViewMode === "COMBINED" ? "nav-btn active" : "nav-btn"
          }
          onClick={() => handleSetViewMode("COMBINED")}
        >
          Kết hợp (3D + 2D)
        </button>
        <button
          type="button"
          aria-pressed={activeViewMode === "3D"}
          className={activeViewMode === "3D" ? "nav-btn active" : "nav-btn"}
          onClick={() => handleSetViewMode("3D")}
        >
          Mô hình Phòng chiếu 3D
        </button>
        <button
          type="button"
          aria-pressed={activeViewMode === "2D"}
          className={activeViewMode === "2D" ? "nav-btn active" : "nav-btn"}
          onClick={() => handleSetViewMode("2D")}
        >
          Sơ đồ ghế 2D
        </button>
      </div>

      {/* 3D Auditorium Section */}
      {(activeViewMode === "3D" || activeViewMode === "COMBINED") && (
        <section aria-labelledby="auditorium-3d-heading" className="card">
          <div className="card-header">
            <div>
              <h3 id="auditorium-3d-heading" className="section-title">
                Không Gian Phòng Chiếu 3D — {staticLayout.layoutName}
              </h3>
              <p className="muted-text compact-p">
                Xoay, thu phóng để quan sát khoảng cách tới màn hình và nhấp
                trực tiếp vào ghế trong không gian 3D để chọn hoặc bỏ chọn (
                {staticLayout.seats.length} ghế).
              </p>
            </div>
          </div>

          <ViewerToolbar store={store} />
          <ViewerCanvas
            store={store}
            webglSupportedOverride={webglSupportedOverride}
          />
          {showStats && <ViewerStats store={store} />}
        </section>
      )}

      {/* 2D Static Seatmap Section */}
      {(activeViewMode === "2D" || activeViewMode === "COMBINED") && (
        <Seatmap2D store={store} layout={staticLayout} />
      )}

      {/* Selected Seats Summary & Next Step CTA */}
      <section
        aria-labelledby="selected-seats-card-heading"
        className="card booking-request-card"
        data-testid="selected-seats-summary-card"
      >
        <div className="card-header">
          <div>
            <h3 id="selected-seats-card-heading" className="section-title">
              Danh sách ghế mong muốn đã chọn (
              <span data-testid="selected-seats-total-count">
                {selectionSummary.selectedSeatCount}
              </span>{" "}
              ghế)
            </h3>
            <p className="muted-text compact-p">
              Vị trí ghế bạn chọn sẽ được đính kèm tự động vào nội dung liên hệ
              đặt vé qua Zalo ở bước tiếp theo.
            </p>
          </div>
        </div>

        {selectionSummary.selectedSeatCount === 0 ? (
          <p className="muted-text" style={{ marginTop: "0.75rem" }}>
            Bạn chưa chọn ghế nào. Hãy nhấp chọn một hoặc nhiều ghế trên mô hình
            3D hoặc sơ đồ 2D ở trên.
          </p>
        ) : (
          <div className="booking-summary-details" style={{ marginTop: "0.875rem" }}>
            <div className="pill-row">
              {selectionSummary.selectedSeats.map((seat) => (
                <span
                  key={seat.seatId}
                  className="badge-pill selected-seat-chip"
                  data-testid={`selected-seat-badge-${seat.seatId}`}
                >
                  {seat.displayLabel} ({SEAT_CATEGORY_LABELS[seat.seatType]})
                </span>
              ))}
            </div>

            <div className="action-row" style={{ marginTop: "1.25rem" }}>
              <button
                type="button"
                className="primary-btn"
                data-testid="bottom-proceed-to-confirm-btn"
                onClick={onContinueToConfirm}
              >
                Tiếp tục xác nhận thông tin ({selectionSummary.selectedSeatCount}{" "}
                ghế) &rarr;
              </button>
              <button
                type="button"
                className="secondary-btn"
                onClick={() => store.clearSelection()}
              >
                Bỏ chọn tất cả
              </button>
            </div>
          </div>
        )}
      </section>
    </div>
  );
}
