import React from 'react';
import { MonitorOff } from 'lucide-react';

export default class Cinema3DErrorBoundary extends React.Component {
  constructor(props) {
    super(props);
    this.state = { hasError: false };
  }

  static getDerivedStateFromError() {
    return { hasError: true };
  }

  render() {
    if (this.state.hasError) {
      return (
        <div className="flex h-full w-full flex-col items-center justify-center rounded-2xl border border-white/10 bg-cinema-surface/90 p-6 text-center">
          <div className="mb-3 flex h-12 w-12 items-center justify-center rounded-full bg-cgv-red/15 text-cgv-red">
            <MonitorOff className="h-6 w-6" />
          </div>
          <h4 className="text-base font-bold text-white">
            Trình duyệt chưa bật hiển thị 3D (WebGL)
          </h4>
          <p className="mt-1.5 max-w-md text-xs leading-relaxed text-zinc-400">
            Bạn vẫn có thể chọn khu vực, hàng ghế mong muốn và số lượng vé bằng các nút chọn nhanh bên dưới.
          </p>
        </div>
      );
    }

    return this.props.children;
  }
}
