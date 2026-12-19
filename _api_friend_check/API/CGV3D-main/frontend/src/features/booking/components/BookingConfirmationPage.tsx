import React, { useMemo, useState } from "react";
import type { SelectedScreeningContext } from "../../viewer/components/StaticSeatSelectionPage";
import { useViewerStore } from "../../viewer/hooks/useViewerStore";
import { SEAT_CATEGORY_LABELS } from "../../viewer/selection/userSeatSelection";
import { viewerStore, type ViewerStore } from "../../viewer/store/viewerStore";
import {
  buildZaloContactLink,
  getZaloContactConfig,
  type ZaloContactConfig,
} from "../../zalo/config/zaloConfig";

export interface BookingConfirmationPageProps {
  readonly screening: SelectedScreeningContext | null;
  readonly onBackToEditSeats: () => void;
  readonly onBackToShowtimes: () => void;
  readonly store?: ViewerStore;
  readonly zaloConfigOverride?: ZaloContactConfig | undefined;
  readonly openExternalUrl?: ((url: string) => boolean) | undefined;
}

function defaultOpenExternalUrl(url: string): boolean {
  if (typeof window === "undefined") {
    return false;
  }
  const opened = window.open(url, "_blank", "noopener,noreferrer");
  return opened !== null;
}

export function BookingConfirmationPage({
  screening,
  onBackToEditSeats,
  onBackToShowtimes,
  store = viewerStore,
  zaloConfigOverride,
  openExternalUrl = defaultOpenExternalUrl,
}: BookingConfirmationPageProps): React.JSX.Element {
  const selectionSummary = useViewerStore((s) => s.selectionSummary, store);
  const staticLayout = useViewerStore((s) => s.staticLayout, store);

  const [copyStatus, setCopyStatus] = useState<"idle" | "copied" | "failed">(
    "idle",
  );
  const [showFallbackHelp, setShowFallbackHelp] = useState<boolean>(false);
  const [contact, setContact] = useState({ name: "", phone: "", notes: "" });
  const [contactConfirmed, setContactConfirmed] = useState(false);

  const zaloConfig = useMemo(
    () => zaloConfigOverride ?? getZaloContactConfig(),
    [zaloConfigOverride],
  );

  const zaloLink = useMemo(() => {
    if (!screening) {
      return null;
    }
    const timeLabel = screening.endTime
      ? `${screening.showTime} - ${screening.endTime}`
      : screening.showTime;
    const link = buildZaloContactLink(zaloConfig, {
      cinemaName: screening.cinemaName,
      movieTitle: screening.movieTitle,
      showDate: screening.showDate,
      showTime: timeLabel,
      roomName: screening.roomName,
      selectedSeats: selectionSummary.selectedSeats,
    });
    return { ...link, message: [link.message, contactConfirmed ? `Người liên hệ: ${contact.name}\nSố điện thoại/Zalo: ${contact.phone}\nGhi chú: ${contact.notes}` : ""].filter(Boolean).join("\n\n") };
  }, [screening, zaloConfig, selectionSummary.selectedSeats, contact, contactConfirmed]);

  if (!screening) {
    return (
      <section
        role="alert"
        className="card status-box empty-box"
        data-testid="confirm-missing-screening"
      >
        <div className="error-detail-stack">
          <h2 className="section-title">Chưa có thông tin suất chiếu</h2>
          <p className="compact-p">
            Vui lòng chọn rạp, phim, suất chiếu và vị trí ghế trước khi xác nhận
            liên hệ đặt vé.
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

  if (selectionSummary.selectedSeatCount === 0) {
    return (
      <section
        role="alert"
        className="card status-box empty-box"
        data-testid="confirm-missing-seats"
      >
        <div className="error-detail-stack">
          <h2 className="section-title">Bạn chưa chọn vị trí ghế</h2>
          <p className="compact-p">
            Hãy quay lại phòng chiếu 3D để chọn ít nhất một ghế mong muốn trước
            khi gửi yêu cầu qua Zalo.
          </p>
          <div className="action-row">
            <button
              type="button"
              className="primary-btn"
              onClick={onBackToEditSeats}
            >
              &larr; Quay lại chọn ghế
            </button>
          </div>
        </div>
      </section>
    );
  }

  const copyMessageToClipboard = async (message: string): Promise<boolean> => {
    try {
      if (
        typeof navigator !== "undefined" &&
        navigator.clipboard &&
        typeof navigator.clipboard.writeText === "function"
      ) {
        await navigator.clipboard.writeText(message);
        setCopyStatus("copied");
        return true;
      }
    } catch {
      // Fall through to manual copy notice
    }
    setCopyStatus("failed");
    return false;
  };

  const handleCopyClick = async () => {
    if (!zaloLink) {
      return;
    }
    await copyMessageToClipboard(zaloLink.message);
  };

  const handleZaloCtaClick = async () => {
    if (!zaloLink) {
      return;
    }
    // Always reveal fallback instructions & attempt convenient clipboard copy
    // because not all Zalo deep links prefill the chat composer automatically.
    setShowFallbackHelp(true);
    await copyMessageToClipboard(zaloLink.message);

    if (zaloLink.isConfigured && zaloLink.href) {
      openExternalUrl(zaloLink.href);
    }
  };

  const seatTypeBreakdown = [
    selectionSummary.countsByType.STANDARD > 0
      ? `${selectionSummary.countsByType.STANDARD} ghế Standard`
      : null,
    selectionSummary.countsByType.VIP > 0
      ? `${selectionSummary.countsByType.VIP} ghế VIP`
      : null,
    selectionSummary.countsByType.SWEETBOX > 0
      ? `${selectionSummary.countsByType.SWEETBOX} ghế Sweetbox`
      : null,
  ]
    .filter(Boolean)
    .join(", ");

  return (
    <div
      className="viewer-page-stack"
      data-testid="booking-confirmation-page"
    >
      {/* Step 5 — Booking Confirmation Summary */}
      <section
        aria-labelledby="step5-confirm-heading"
        className="card selection-stepper-card"
      >
        <div className="card-header">
          <div>
            <span className="step-kicker">Bước 5 / 6</span>
            <h2 id="step5-confirm-heading" className="section-title">
              Xác Nhận Thông Tin Yêu Cầu Đặt Vé
            </h2>
            <p className="muted-text compact-p">
              Kiểm tra kỹ thông tin suất chiếu và các vị trí ghế mong muốn trước
              khi liên hệ người cung cấp vé qua Zalo.
            </p>
          </div>
          <div className="pill-row">
            <button
              type="button"
              className="secondary-btn"
              data-testid="back-to-edit-seats-btn"
              onClick={onBackToEditSeats}
            >
              &larr; Quay lại chỉnh sửa ghế
            </button>
            <button
              type="button"
              className="secondary-btn"
              onClick={onBackToShowtimes}
            >
              Đổi suất chiếu
            </button>
          </div>
        </div>

        <dl className="confirmation-summary-grid" data-testid="confirmation-summary-grid">
          <div className="confirmation-item">
            <dt className="muted-text">Rạp chiếu</dt>
            <dd data-testid="confirm-cinema-name">
              <strong>{screening.cinemaName}</strong>
              {screening.cinemaAddress ? (
                <div className="muted-text compact-p">
                  {screening.cinemaAddress}
                </div>
              ) : null}
            </dd>
          </div>

          <div className="confirmation-item">
            <dt className="muted-text">Phim</dt>
            <dd data-testid="confirm-movie-title">
              <strong>{screening.movieTitle}</strong>
              {screening.formatName ? (
                <div className="muted-text compact-p">
                  Định dạng: {screening.formatName}
                </div>
              ) : null}
            </dd>
          </div>

          <div className="confirmation-item">
            <dt className="muted-text">Ngày chiếu</dt>
            <dd data-testid="confirm-show-date">
              <strong>{screening.showDate}</strong>
            </dd>
          </div>

          <div className="confirmation-item">
            <dt className="muted-text">Giờ chiếu</dt>
            <dd data-testid="confirm-show-time">
              <strong>
                {screening.showTime}
                {screening.endTime ? ` – ${screening.endTime}` : ""}
              </strong>
            </dd>
          </div>

          <div className="confirmation-item">
            <dt className="muted-text">Phòng chiếu</dt>
            <dd data-testid="confirm-room-name">
              <strong>{screening.roomName || "Theo suất chiếu"}</strong>
              <div className="muted-text compact-p">
                Sơ đồ: {staticLayout.layoutName}
              </div>
            </dd>
          </div>

          <div className="confirmation-item">
            <dt className="muted-text">
              Ghế mong muốn ({selectionSummary.selectedSeatCount} ghế)
            </dt>
            <dd data-testid="confirm-selected-seats">
              <div className="pill-row" style={{ marginBottom: "0.35rem" }}>
                {selectionSummary.selectedSeats.map((seat) => (
                  <span key={seat.seatId} className="badge-pill selected-seat-chip">
                    {seat.displayLabel} ({SEAT_CATEGORY_LABELS[seat.seatType]})
                  </span>
                ))}
              </div>
              {seatTypeBreakdown && (
                <div className="muted-text compact-p">
                  Loại ghế: {seatTypeBreakdown}
                </div>
              )}
            </dd>
          </div>
        </dl>
      </section>

      <div
        role="note"
        className="priority-seat-notice"
        data-testid="confirm-priority-disclaimer"
      >
        <strong>Lưu ý:</strong> Vị trí ghế bạn chọn là yêu cầu ưu tiên. Tình
        trạng ghế thực tế sẽ được người cung cấp vé kiểm tra và xác nhận. Hệ
        thống không tự động giữ ghế hay thu tiền trực tuyến.
      </div>

      {/* Step 6 — Direct Zalo Contact */}
      <section className="card" aria-labelledby="contact-heading">
        <span className="step-kicker">Thông tin liên hệ</span><h2 id="contact-heading">Chuẩn bị lời nhắn cho tư vấn viên</h2>
        <p className="muted-text">Thông tin chỉ ở trong phiên hiện tại và được thêm vào nội dung sao chép khi bạn xác nhận. Bạn chủ động gửi tin nhắn trong Zalo.</p>
        <form onSubmit={event => { event.preventDefault(); setContactConfirmed(true); }}>
          <div className="contact-fields">
            <label>Họ và tên<input className="text-input" required maxLength={100} autoComplete="name" value={contact.name} onChange={event => { setContactConfirmed(false); setContact({ ...contact, name: event.target.value }); }} /></label>
            <label>Số điện thoại / Zalo<input className="text-input" required type="tel" pattern="[+0-9 ()-]{8,20}" maxLength={20} autoComplete="tel" value={contact.phone} onChange={event => { setContactConfirmed(false); setContact({ ...contact, phone: event.target.value }); }} /></label>
            <label>Ghi chú<textarea className="text-input" maxLength={1000} value={contact.notes} onChange={event => { setContactConfirmed(false); setContact({ ...contact, notes: event.target.value }); }} /></label>
          </div><div className="action-row"><button className="primary-btn" type="submit">Thêm vào nội dung liên hệ →</button>{contactConfirmed && <p role="status">✓ Đã chuẩn bị thông tin. Chưa gửi yêu cầu hoặc giữ ghế.</p>}</div>
        </form>
      </section>
      {zaloLink && (
        <section
          aria-labelledby="step6-zalo-heading"
          className="card zalo-contact-card"
          data-testid="zalo-contact-section"
        >
          <span className="step-kicker">Bước 6 / 6</span>
          <h3 id="step6-zalo-heading" className="section-title">
            Liên Hệ Người Cung Cấp Vé Qua Zalo ({zaloConfig.displayName})
          </h3>
          <p className="muted-text compact-p">
            Nội dung đặt vé đã được tổng hợp sẵn bên dưới. Nhấn nút liên hệ để
            mở Zalo, dán hoặc kiểm tra lại nội dung và{" "}
            <strong>chủ động nhấn Gửi</strong> trên ứng dụng Zalo.
          </p>

          {!zaloConfig.isConfigured && zaloConfig.configurationNotice && (
            <div
              role="alert"
              className="status-box warning-box"
              data-testid="zalo-unconfigured-warning"
            >
              <strong>Chưa thiết lập địa chỉ Zalo:</strong>{" "}
              {zaloConfig.configurationNotice}
            </div>
          )}

          <div className="zalo-message-box">
            <div className="zalo-message-header">
              <label htmlFor="zalo-message-textarea" className="form-label">
                Nội dung tin nhắn đặt vé chuẩn bị sẵn:
              </label>
              <button
                type="button"
                className="secondary-btn compact-btn"
                data-testid="copy-zalo-message-btn"
                onClick={() => void handleCopyClick()}
              >
                {copyStatus === "copied"
                  ? "Đã sao chép nội dung!"
                  : "Sao chép nội dung"}
              </button>
            </div>
            <textarea
              id="zalo-message-textarea"
              data-testid="zalo-message-preview"
              className="zalo-message-textarea"
              readOnly
              rows={8}
              value={zaloLink.message}
            />
          </div>

          <div className="action-row zalo-cta-row">
            <button
              type="button"
              className="primary-btn zalo-cta-btn"
              data-testid="zalo-contact-cta"
              disabled={!zaloConfig.isConfigured}
              onClick={() => void handleZaloCtaClick()}
            >
              {zaloConfig.ctaText}
            </button>

            <button
              type="button"
              className="secondary-btn"
              onClick={onBackToEditSeats}
            >
              Chỉnh sửa lại ghế
            </button>
          </div>

          {/* Fallback Instructions (always visible if unconfigured, or after clicking CTA / toggle) */}
          {(showFallbackHelp || !zaloConfig.isConfigured || copyStatus !== "idle") && (
            <div
              role="region"
              aria-label="Hướng dẫn dự phòng khi mở Zalo"
              className="zalo-fallback-panel"
              data-testid="zalo-fallback-panel"
            >
              <strong>
                Không tự động mở được ứng dụng Zalo hoặc chưa có sẵn nội dung?
              </strong>
              <ul className="meta-list">
                <li>
                  {copyStatus === "copied"
                    ? "Nội dung đặt vé đã được sao chép vào bộ nhớ tạm. Khi cửa sổ chat Zalo mở ra, bạn chỉ cần Dán (Ctrl+V / Chạm giữ → Dán) và nhấn Gửi."
                    : "Nhấn nút “Sao chép nội dung” hoặc bôi đen toàn bộ khung văn bản phía trên để sao chép thông tin ghế."}
                </li>
                {zaloLink.href && (
                  <li>
                    Liên kết mở Zalo trực tiếp:{" "}
                    <a
                      href={zaloLink.href}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="zalo-direct-link"
                      data-testid="zalo-fallback-direct-link"
                    >
                      {zaloLink.baseHref}
                    </a>
                  </li>
                )}
                {zaloConfig.zaloId && (
                  <li>
                    Hoặc mở ứng dụng Zalo trên điện thoại/máy tính và tìm kiếm
                    ID / Số điện thoại:{" "}
                    <code className="code-pill">{zaloConfig.zaloId}</code>
                  </li>
                )}
              </ul>
            </div>
          )}
        </section>
      )}
    </div>
  );
}
