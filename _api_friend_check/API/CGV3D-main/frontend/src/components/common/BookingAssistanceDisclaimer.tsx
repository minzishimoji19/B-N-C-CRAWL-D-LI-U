import React from "react";

export function BookingAssistanceDisclaimer(): React.JSX.Element {
  return (
    <aside
      aria-label="Thông báo dịch vụ hỗ trợ đặt vé độc lập"
      className="disclaimer-banner"
    >
      <strong>Nền tảng hỗ trợ chọn ghế 3D độc lập:</strong> Vị trí ghế bạn chọn
      là yêu cầu ưu tiên để gửi cho người cung cấp vé qua Zalo. Việc chọn ghế
      trên website <em>không giữ chỗ hay xác nhận đặt vé tự động</em> trên hệ
      thống CGV.
    </aside>
  );
}
