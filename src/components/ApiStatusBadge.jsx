import React from 'react';
import { RefreshCw } from 'lucide-react';
import { USE_MOCK_API } from '../services/cinemaApi';

const ENDPOINT_LABELS = {
  movies: 'Phim',
  cinemas: 'Rạp',
  showtimes: 'Suất chiếu',
};

export default function ApiStatusBadge({
  apiStatus,
  isRetrying = false,
  onRetry,
  compact = false,
}) {
  if (USE_MOCK_API) return null;
  const mode = isRetrying ? 'checking' : apiStatus?.mode || 'checking';
  const isLive = mode === 'live';
  if (isLive) return null;
  const isChecking = mode === 'checking';
  const isPartial = mode === 'partial_upstream_error';
  const isUpstream = mode === 'upstream_error';

  const statusCode =
    apiStatus?.endpoints?.showtimes?.statusCode || apiStatus?.lastStatusCode || 502;
  const errorCode =
    apiStatus?.endpoints?.showtimes?.errorCode || apiStatus?.lastErrorCode || '';

  const liveLabels = (apiStatus?.liveEndpoints || [])
    .map((k) => ENDPOINT_LABELS[k] || k)
    .join(' & ');

  let statusLabel = 'Dữ liệu mẫu (backend chưa bật)';
  let containerStyle = 'border-amber-500/30 bg-amber-500/10 text-amber-200';
  let dotStyle = 'bg-amber-400';

  if (isChecking) {
    statusLabel = 'Đang kết nối API...';
    containerStyle = 'border-sky-500/30 bg-sky-500/10 text-sky-200';
    dotStyle = 'animate-pulse bg-sky-400';
  } else if (isLive) {
    statusLabel = 'API thật';
    containerStyle = 'border-emerald-500/30 bg-emerald-500/10 text-emerald-200';
    dotStyle = 'bg-emerald-400';
  } else if (isPartial) {
    statusLabel = compact
      ? `CGV upstream lỗi (${statusCode}) • Tạm dùng lịch chiếu mẫu`
      : `API thật (${liveLabels || 'Phim & Rạp'}) • Suất chiếu lỗi upstream (${statusCode})`;
    containerStyle = 'border-sky-500/35 bg-sky-500/10 text-sky-100';
    dotStyle = 'bg-sky-400';
  } else if (isUpstream) {
    statusLabel = `Backend đang chạy • CGV upstream lỗi (${statusCode})`;
    containerStyle = 'border-orange-500/35 bg-orange-500/10 text-orange-200';
    dotStyle = 'bg-orange-400';
  }

  const detailHint =
    !isLive && !isChecking && apiStatus?.lastError ? apiStatus.lastError : '';

  return (
    <div
      className={`flex flex-wrap items-center justify-between gap-2 rounded-xl border px-3 py-1.5 text-xs ${containerStyle}`}
      title={detailHint || apiStatus?.baseUrl || ''}
    >
      <div className="flex flex-wrap items-center gap-2">
        <span className={`h-2 w-2 rounded-full ${dotStyle}`} />
        <span className="font-semibold">{statusLabel}</span>
        {!compact && (isPartial || isUpstream) && (
          <span className="rounded bg-black/35 px-1.5 py-0.5 text-[10px] font-mono text-amber-300">
            HTTP {statusCode}
            {errorCode ? ` • ${errorCode}` : ''}
          </span>
        )}
        {!compact && !isLive && !isChecking && !isPartial && !isUpstream && apiStatus?.lastStatusCode && (
          <span className="rounded bg-black/30 px-1.5 py-0.5 text-[10px] font-mono text-amber-300">
            HTTP {apiStatus.lastStatusCode}
          </span>
        )}
      </div>

      {onRetry && (
        <button
          type="button"
          disabled={isRetrying}
          onClick={onRetry}
          className="inline-flex items-center gap-1 rounded-lg border border-white/15 bg-black/35 px-2.5 py-1 text-[11px] font-bold text-white transition hover:bg-white/15 disabled:opacity-50 cursor-pointer"
        >
          <RefreshCw className={`h-3 w-3 ${isRetrying ? 'animate-spin' : ''}`} />
          <span>{isRetrying ? 'Đang thử...' : 'Thử kết nối lại API'}</span>
        </button>
      )}
    </div>
  );
}
