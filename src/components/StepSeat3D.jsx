import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
  ArrowRight,
  CheckCircle2,
  Eye,
  Film,
  Info,
  MapPin,
  RefreshCw,
  RotateCcw,
  Sparkles,
  Ticket,
  X,
} from 'lucide-react';
import CinemaScene from './cinema3d/CinemaScene';
import { getStandardAuditoriumLayout } from '../config/cinemaFormats';
import { formatVND } from '../data/cinemaData';
import { HAS_REALTIME_SEAT_API, USE_REAL_ROOM_LAYOUTS } from '../services/cinemaApi';

const MAX_TICKETS = 8;

const TIER_META = {
  standard: {
    shortLabel: 'Ghế Thường',
    badge: 'Tiêu chuẩn',
  },
  vip: {
    shortLabel: 'Ghế VIP',
    badge: 'Khuyên chọn',
  },
  sweetbox: {
    shortLabel: 'Sweetbox',
    badge: 'Cặp đôi',
  },
};

function normalizeTierKey(rawType = '') {
  const val = String(rawType || '')
    .trim()
    .toLowerCase();
  if (!val || val === 's' || val === 'standard' || val === 'regular' || val === 'thuong') {
    return 'standard';
  }
  if (val === 'v' || val === 'vip') {
    return 'vip';
  }
  if (val === 'b' || val === 'sweetbox' || val === 'sweet box') {
    return 'sweetbox';
  }
  return val;
}

function formatExtraTierLabel(key) {
  return key
    .split(/[\s_-]+/)
    .filter(Boolean)
    .map((w) => w.charAt(0).toUpperCase() + w.slice(1))
    .join(' ');
}

function buildTierZones(formatLayout) {
  const allSeats = formatLayout?.allSeats || [];
  if (allSeats.length === 0) return [];
  const stepDepth = formatLayout?.config?.seating?.stepDepth || 1.28;
  const groups = new Map();

  for (const seat of allSeats) {
    const key = normalizeTierKey(seat.tier || seat.seat_type_name || seat.type || 'standard');
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push(seat);
  }

  const coreOrder = ['standard', 'vip', 'sweetbox'];
  const extraKeys = [...groups.keys()].filter((k) => !coreOrder.includes(k)).sort();
  const orderedKeys = [...coreOrder.filter((k) => groups.has(k)), ...extraKeys];

  return orderedKeys.map((key) => {
    const seats = groups.get(key);
    let minX = Infinity;
    let maxX = -Infinity;
    let minY = Infinity;
    let maxY = -Infinity;
    let minZ = Infinity;
    let maxZ = -Infinity;
    const rowSet = new Set();

    for (const s of seats) {
      const halfW = s.type === 'sweetbox' ? 0.72 : 0.37;
      minX = Math.min(minX, s.x - halfW);
      maxX = Math.max(maxX, s.x + halfW);
      minY = Math.min(minY, s.y);
      maxY = Math.max(maxY, s.y + 1.25);
      minZ = Math.min(minZ, s.z - stepDepth / 2);
      maxZ = Math.max(maxZ, s.z + stepDepth / 2);
      if (s.row) rowSet.add(s.row);
    }

    const rowLabels = [...rowSet];
    const rowText =
      rowLabels.length > 1
        ? `Hàng ${rowLabels[0]}–${rowLabels[rowLabels.length - 1]}`
        : rowLabels.length === 1
          ? `Hàng ${rowLabels[0]}`
          : '';
    const unitLabel = key === 'sweetbox' ? `${seats.length} cặp` : `${seats.length} ghế`;
    const meta = TIER_META[key] || {
      shortLabel: formatExtraTierLabel(key),
      badge: 'Hạng riêng',
    };

    return {
      id: key,
      shortLabel: meta.shortLabel,
      badge: meta.badge,
      subtitle: rowText ? `${rowText} • ${unitLabel}` : unitLabel,
      seats,
      seatIds: seats.map((s) => s.id),
      rowLabels,
      bounds: {
        minX: Number(minX.toFixed(2)),
        maxX: Number(maxX.toFixed(2)),
        minY: Number(minY.toFixed(2)),
        maxY: Number(maxY.toFixed(2)),
        minZ: Number(minZ.toFixed(2)),
        maxZ: Number(maxZ.toFixed(2)),
      },
    };
  });
}

const SEAT_TYPE_STYLE = {
  standard: 'bg-zinc-800/80 border-zinc-600/50 text-zinc-200 hover:border-white/60',
  vip: 'bg-red-950/60 border-red-500/40 text-red-100 hover:border-amber-400',
  sweetbox: 'bg-pink-950/60 border-pink-500/45 text-pink-100 hover:border-pink-300',
};

function formatDisplayDate(raw) {
  const val = String(raw || '').trim();
  if (!val) return '';
  const iso = val.match(/^(\d{4})-(\d{2})-(\d{2})/);
  if (iso) return `${iso[3]}/${iso[2]}/${iso[1]}`;
  return val;
}

export default function StepSeat3D({
  movie,
  cinema,
  selectedDate = '',
  showtime,
  seatLayout,
  isLoadingSeatMap = false,
  onRefreshSeatMap,
  viewMode,
  selectedSeats = [],
  povSeat,
  onToggleSeat,
  onSelectSeatForPov,
  onRemoveSeat,
  onBackToOverview,
  onProceed,
}) {
  const [activeZoneId, setActiveZoneId] = useState('all');
  const [limitNotice, setLimitNotice] = useState('');

  const formatLayout = useMemo(
    () => getStandardAuditoriumLayout(seatLayout || null),
    [seatLayout]
  );

  const quickZones = useMemo(() => buildTierZones(formatLayout), [formatLayout]);
  const rows = formatLayout.rows;

  useEffect(() => {
    if (activeZoneId !== 'all' && !quickZones.some((z) => z.id === activeZoneId)) {
      setActiveZoneId('all');
    }
  }, [activeZoneId, quickZones]);
  const selectedSeatIds = useMemo(
    () => selectedSeats.map((s) => s.id),
    [selectedSeats]
  );
  const selectedSeatSet = useMemo(
    () => new Set(selectedSeatIds),
    [selectedSeatIds]
  );

  const activePovSeat = povSeat || selectedSeats[selectedSeats.length - 1] || null;
  const isPovActive = viewMode === 'pov' && Boolean(activePovSeat);

  const ticketCount = useMemo(
    () => selectedSeats.reduce((sum, s) => sum + (s.span || 1), 0),
    [selectedSeats]
  );

  const pricing = useMemo(() => {
    const baseOrig = showtime?.originalBasePrice || 110000;
    const baseKtea = showtime?.kteaBasePrice || 85000;

    return selectedSeats.reduce(
      (acc, seat) => {
        const span = seat.span || 1;
        const orig =
          seat.originalPrice ||
          (seat.type === 'sweetbox'
            ? baseOrig * 2 + 20000
            : seat.type === 'vip'
              ? baseOrig + 15000
              : baseOrig * span);
        const ktea =
          seat.kteaPrice ||
          (seat.type === 'sweetbox'
            ? baseKtea * 2 + 10000
            : seat.type === 'vip'
              ? baseKtea + 10000
              : baseKtea * span);
        acc.originalTotal += orig;
        acc.kteaTotal += ktea;
        return acc;
      },
      { originalTotal: 0, kteaTotal: 0 }
    );
  }, [selectedSeats, showtime]);

  const savedAmount = Math.max(0, pricing.originalTotal - pricing.kteaTotal);

  const handle3DSeatSelect = useCallback(
    (seat) => {
      if (!seat || seat.status === 'sold' || seat.status === 'holding') return;
      setLimitNotice('');

      if (selectedSeatSet.has(seat.id)) {
        onRemoveSeat?.(seat.id);
        return;
      }

      const addCount = seat.span || 1;
      if (ticketCount + addCount > MAX_TICKETS) {
        setLimitNotice(`Tối đa ${MAX_TICKETS} vé mỗi đơn. Bỏ bớt ghế trước khi chọn thêm.`);
        return;
      }

      onSelectSeatForPov?.(seat);
    },
    [selectedSeatSet, ticketCount, onRemoveSeat, onSelectSeatForPov]
  );

  const handle2DSeatToggle = (seat) => {
    if (isPovActive) return;
    if (!seat || seat.status === 'sold' || seat.status === 'holding') return;
    setLimitNotice('');

    if (!selectedSeatSet.has(seat.id)) {
      const addCount = seat.span || 1;
      if (ticketCount + addCount > MAX_TICKETS) {
        setLimitNotice(`Tối đa ${MAX_TICKETS} vé mỗi đơn. Bỏ bớt ghế trước khi chọn thêm.`);
        return;
      }
    }

    onToggleSeat?.(seat);
  };

  const handleQuickZoneClick = (zone) => {
    if (isPovActive) return;
    setActiveZoneId((prev) => (prev === zone.id ? 'all' : zone.id));
  };

  const displayShowDate = formatDisplayDate(
    showtime?.date || showtime?.showDate || selectedDate
  );

  return (
    <div className="space-y-5">
      {/* Thanh ngữ cảnh suất chiếu + nút làm mới sơ đồ ghế */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-2">
          {movie && (
            <div className="inline-flex items-center gap-1.5 rounded-xl bg-white/5 border border-white/10 px-3 py-2 text-xs text-zinc-200">
              <span className="font-semibold text-white truncate max-w-[180px]">{movie.title}</span>
            </div>
          )}
          {cinema && (
            <div className="inline-flex items-center gap-1.5 rounded-xl bg-white/5 border border-white/10 px-3 py-2 text-xs text-zinc-300">
              <span className="truncate max-w-[180px]">{cinema.name}</span>
            </div>
          )}
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {USE_REAL_ROOM_LAYOUTS &&
            (seatLayout?.isRealLayout ? (
              <span className="inline-flex items-center gap-1.5 rounded-xl bg-emerald-500/15 border border-emerald-500/35 px-2.5 py-1.5 text-[11px] font-bold text-emerald-300">
                <CheckCircle2 className="w-3.5 h-3.5" />
                Sơ đồ thật • {seatLayout.rows} hàng × {seatLayout.cols} cột
              </span>
            ) : (
              <span className="inline-flex items-center rounded-xl bg-white/5 border border-white/10 px-2.5 py-1.5 text-[11px] font-semibold text-zinc-400">
                Sơ đồ tiêu chuẩn
              </span>
            ))}

          {showtime && (
            <div className="inline-flex flex-wrap items-center gap-2 rounded-xl bg-white/5 border border-white/10 px-3 py-2 text-xs text-zinc-200">
              <span className="font-bold text-amber-300">{showtime.startTime}</span>
              <span className="text-zinc-500">•</span>
              <span>{showtime.roomName}</span>
              <span className="text-zinc-500">•</span>
              <span className="text-zinc-300">{showtime.languageType}</span>
            </div>
          )}

          {HAS_REALTIME_SEAT_API && (
            <button
              type="button"
              disabled={isLoadingSeatMap}
              onClick={onRefreshSeatMap}
              className="inline-flex items-center gap-1.5 rounded-xl bg-white/5 hover:bg-white/10 border border-white/15 px-3 py-2 text-xs font-semibold text-zinc-200 transition cursor-pointer disabled:opacity-50"
            >
              <RefreshCw className={`w-3.5 h-3.5 ${isLoadingSeatMap ? 'animate-spin text-amber-400' : ''}`} />
              <span>{isLoadingSeatMap ? 'Đang tải...' : 'Làm mới sơ đồ ghế'}</span>
            </button>
          )}
        </div>
      </div>

      {/* Chọn nhanh khu vực theo hạng ghế (Zoom cận trong 3D) */}
      <div
        className={`grid grid-cols-2 gap-3 ${
          quickZones.length <= 2
            ? 'lg:grid-cols-2'
            : quickZones.length === 3
              ? 'lg:grid-cols-3'
              : 'lg:grid-cols-4'
        }`}
      >
        {quickZones.map((zone) => {
          const isZoneSelected = activeZoneId === zone.id;
          const displayShowDate = formatDisplayDate(
    showtime?.date || showtime?.showDate || selectedDate
  );

  return (
            <button
              key={zone.id}
              type="button"
              disabled={isPovActive}
              onClick={() => handleQuickZoneClick(zone)}
              className={`rounded-xl border p-3 text-left transition-all ${
                isPovActive
                  ? 'opacity-50 cursor-not-allowed bg-white/[0.02] border-white/5'
                  : isZoneSelected
                    ? 'bg-amber-500/15 border-amber-400 text-white shadow-md shadow-amber-950/20 cursor-pointer'
                    : 'bg-white/[0.03] border-white/10 text-zinc-300 hover:border-white/25 hover:bg-white/[0.06] cursor-pointer'
              }`}
            >
              <div className="flex items-center justify-between gap-2">
                <span className="text-xs font-bold text-white">{zone.shortLabel}</span>
                <span className="text-[10px] px-1.5 py-0.5 rounded bg-white/10 text-amber-300 font-semibold">
                  {zone.badge}
                </span>
              </div>
              <p className="text-[11px] text-zinc-400 mt-1 line-clamp-1">{zone.subtitle}</p>
            </button>
          );
        })}
      </div>

      {/* Khung 3D tương tác */}
      <div className="relative rounded-2xl overflow-hidden border border-white/15 bg-[#09090f] shadow-2xl h-[430px] sm:h-[510px]">
        {!(isLoadingSeatMap && !seatLayout) && (
          <CinemaScene
            movieTitle={movie?.title || 'CGV 2D'}
            movieBackdrop={movie?.backdrop || movie?.banner || movie?.thumbnail || ''}
            moviePoster={movie?.poster || movie?.thumbnail || movie?.posterCandidates?.[0] || ''}
            moviePosterCandidates={movie?.posterCandidates || []}
            cinemaName={cinema?.name || ''}
            roomName={showtime?.roomName || ''}
            showtimeText={showtime?.startTime || ''}
            showDate={displayShowDate}
            formatLabel={showtime?.languageType || showtime?.format || '2D'}
            format="2D"
            formatLayout={formatLayout}
            activeZoneId={activeZoneId}
            zones={quickZones}
            onSelectZone={setActiveZoneId}
            viewMode={viewMode}
            selectedSeat={activePovSeat}
            selectedSeatIds={selectedSeatIds}
            povSeat={activePovSeat}
            onSelectSeat={handle3DSeatSelect}
            onBackToOverview={onBackToOverview}
          />
        )}

        {isLoadingSeatMap && (
          <div className="absolute inset-0 z-30 bg-black/70 backdrop-blur-sm flex items-center justify-center">
            <div className="flex items-center gap-2.5 rounded-xl bg-zinc-900/95 border border-white/15 px-4 py-3 text-sm text-white">
              <RefreshCw className="w-4 h-4 animate-spin text-amber-400" />
              <span>Đang tải sơ đồ ghế thật của phòng chiếu...</span>
            </div>
          </div>
        )}
      </div>

      {limitNotice && (
        <div className="rounded-xl border border-amber-500/40 bg-amber-500/10 px-4 py-2.5 text-xs sm:text-sm text-amber-200 flex items-center gap-2">
          <Info className="w-4 h-4 shrink-0 text-amber-400" />
          <span>{limitNotice}</span>
        </div>
      )}

      {/* Chú thích 5+ trạng thái ghế */}
      <div className="rounded-2xl border border-white/10 bg-[#14141c] p-4 flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-4 text-xs text-zinc-300">
          <span className="inline-flex items-center gap-1.5">
            <span className="w-3.5 h-3.5 rounded bg-zinc-700 border border-zinc-500" />
            Ghế Thường
          </span>
          <span className="inline-flex items-center gap-1.5">
            <span className="w-3.5 h-3.5 rounded bg-red-900 border border-red-400" />
            Ghế VIP
          </span>
          <span className="inline-flex items-center gap-1.5">
            <span className="w-5 h-3.5 rounded bg-pink-900 border border-pink-400" />
            Sweetbox (2 vé)
          </span>
          <span className="inline-flex items-center gap-1.5">
            <span className="w-3.5 h-3.5 rounded bg-amber-400 border border-amber-200" />
            Đang chọn
          </span>
          {HAS_REALTIME_SEAT_API && (
            <>
              <span className="inline-flex items-center gap-1.5">
                <span className="w-3.5 h-3.5 rounded bg-zinc-800/70 border border-zinc-700 opacity-60" />
                Đã bán
              </span>
              <span className="inline-flex items-center gap-1.5">
                <span className="w-3.5 h-3.5 rounded bg-amber-700/70 border border-amber-500/60" />
                Đang giữ chỗ
              </span>
            </>
          )}
        </div>

        {isPovActive && (
          <button
            type="button"
            onClick={onBackToOverview}
            className="inline-flex items-center gap-1.5 rounded-xl bg-amber-400 text-zinc-950 px-3 py-1.5 text-xs font-bold hover:brightness-110 transition cursor-pointer"
          >
            <RotateCcw className="w-3.5 h-3.5" />
            <span>Quay lại chọn ghế</span>
          </button>
        )}
      </div>

      {/* Sơ đồ chọn nhanh 2D đồng bộ 100% */}
      <div
        className={`rounded-2xl border border-white/10 bg-[#14141c] p-4 sm:p-5 transition-opacity ${
          isPovActive ? 'opacity-50 pointer-events-none' : ''
        }`}
      >
        <div className="flex items-center justify-between gap-2 mb-4">
          <div className="text-sm font-semibold text-white">
            Chọn nhanh trên sơ đồ 2D (tối đa {MAX_TICKETS} vé)
          </div>
          <span className="text-xs text-zinc-400">
            Đã chọn: <strong className="text-amber-300">{ticketCount}/{MAX_TICKETS}</strong> vé
          </span>
        </div>

        <div className="w-full max-w-2xl mx-auto mb-5">
          <div className="h-1.5 rounded-full bg-gradient-to-r from-transparent via-zinc-400/60 to-transparent" />
          <p className="text-center text-[10px] tracking-[0.22em] uppercase text-zinc-500 mt-1">
            Màn hình chiếu
          </p>
        </div>

        <div className="overflow-x-auto pb-2">
          <div className="mx-auto w-max min-w-[540px] space-y-1.5">
            {(() => {
              const totalCols = Math.max(
                Number(seatLayout?.cols || 0),
                ...rows.flatMap((r) =>
                  r.seats.map((s) => s.col + ((s.span || 1) - 1))
                ),
                10
              );

              return rows.map((rowObj) => {
                const seatByCol = new Map();
                rowObj.seats.forEach((s) => seatByCol.set(s.col, s));
                const cells = [];

                for (let c = 1; c <= totalCols; c++) {
                  const seat = seatByCol.get(c);
                  if (!seat) {
                    cells.push(
                      <span
                        key={`gap-${rowObj.row}-${c}`}
                        className="w-9 sm:w-10 h-8 shrink-0"
                        aria-hidden="true"
                      />
                    );
                    continue;
                  }

                  const span = seat.span || 1;
                  if (span > 1) {
                    c += span - 1;
                  }

                  const status = seat.status || 'available';
                  const isSelected = selectedSeatSet.has(seat.id);
                  const isBlocked = status === 'sold' || status === 'holding';

                  let btnClass = SEAT_TYPE_STYLE[seat.type] || SEAT_TYPE_STYLE.standard;
                  if (status === 'sold') {
                    btnClass =
                      'bg-zinc-900/80 border-zinc-800 text-zinc-600 cursor-not-allowed line-through';
                  } else if (status === 'holding') {
                    btnClass =
                      'bg-amber-950/60 border-amber-700/60 text-amber-500/80 cursor-not-allowed';
                  } else if (isSelected) {
                    btnClass =
                      'bg-amber-400 border-amber-200 text-zinc-950 font-extrabold shadow-md shadow-amber-500/20';
                  }

                  cells.push(
                    <button
                      key={seat.id}
                      type="button"
                      disabled={isBlocked || isPovActive}
                      title={
                        status === 'sold'
                          ? `${seat.code} • Đã bán`
                          : status === 'holding'
                            ? `${seat.code} • Đang giữ chỗ`
                            : `${seat.code} • ${formatVND(seat.kteaPrice || showtime?.kteaBasePrice || 85000)}`
                      }
                      onClick={() => handle2DSeatToggle(seat)}
                      className={`h-8 shrink-0 rounded-lg border text-[11px] font-semibold transition-all ${
                        span >= 2 ? 'w-[78px] sm:w-[86px] px-1.5' : 'w-9 sm:w-10'
                      } ${!isBlocked && !isPovActive ? 'cursor-pointer' : ''} ${btnClass}`}
                    >
                      {seat.code}
                    </button>
                  );
                }

                const displayShowDate = formatDisplayDate(
    showtime?.date || showtime?.showDate || selectedDate
  );

  return (
                  <div
                    key={rowObj.row}
                    className={`flex items-center justify-center gap-1.5 ${
                      rowObj.hasWalkwayBefore ? 'mt-4' : ''
                    }`}
                  >
                    <span className="w-6 shrink-0 text-xs font-bold text-zinc-400 text-center">
                      {rowObj.row}
                    </span>
                    <div className="flex items-center gap-1.5">{cells}</div>
                    <span className="w-6 shrink-0 text-xs font-bold text-zinc-400 text-center">
                      {rowObj.row}
                    </span>
                  </div>
                );
              });
            })()}
          </div>
        </div>
      </div>

      {/* Thanh tóm tắt ghế đã chọn + CTA sang Bước 5 */}
      <div className="rounded-2xl border border-amber-400/25 bg-gradient-to-r from-[#191622] to-[#17121b] p-4 sm:p-5 space-y-4">
        <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-4">
          <div className="space-y-2">
            <div className="flex items-center gap-2 text-xs text-zinc-400">
              <Ticket className="w-4 h-4 text-amber-400" />
              <span>
                Ghế đã chọn ({ticketCount} vé):
              </span>
            </div>

            {selectedSeats.length === 0 ? (
              <p className="text-sm text-zinc-400">
                Chưa chọn ghế nào. Chạm vào ghế trên phòng 3D hoặc sơ đồ 2D để chọn.
              </p>
            ) : (
              <div className="flex flex-wrap items-center gap-2">
                {selectedSeats.map((seat) => (
                  <span
                    key={seat.id}
                    className="inline-flex items-center gap-1.5 rounded-lg bg-amber-400/15 border border-amber-400/40 px-2.5 py-1 text-xs font-bold text-amber-200"
                  >
                    <span>{seat.code}</span>
                    {seat.type === 'sweetbox' && (
                      <span className="text-[10px] text-pink-300 font-semibold">(2 vé)</span>
                    )}
                    <button
                      type="button"
                      onClick={() => onRemoveSeat?.(seat.id)}
                      className="rounded hover:bg-white/10 p-0.5 text-amber-300 hover:text-white cursor-pointer"
                      aria-label={`Bỏ ghế ${seat.code}`}
                    >
                      <X className="w-3 h-3" />
                    </button>
                  </span>
                ))}
              </div>
            )}
          </div>

          <div className="flex flex-col sm:flex-row sm:items-center gap-4">
            {selectedSeats.length > 0 && (
              <div className="text-left sm:text-right">
                <div className="flex items-center sm:justify-end gap-2">
                  {pricing.originalTotal > 0 && (
                    <span className="text-xs text-zinc-500 line-through">
                      {formatVND(pricing.originalTotal)}
                    </span>
                  )}
                  {savedAmount > 0 && (
                    <span className="inline-flex items-center gap-1 rounded-full bg-emerald-500/20 border border-emerald-500/35 px-2 py-0.5 text-[11px] font-bold text-emerald-300">
                      Tiết kiệm {formatVND(savedAmount)}
                    </span>
                  )}
                </div>
                <div className="text-xl sm:text-2xl font-black text-amber-300 mt-0.5">
                  {formatVND(pricing.kteaTotal)}
                </div>
              </div>
            )}

            <button
              type="button"
              disabled={selectedSeats.length === 0}
              onClick={onProceed}
              className="inline-flex items-center justify-center gap-2 rounded-xl bg-gradient-to-r from-red-600 to-amber-500 px-5 py-3 text-sm font-extrabold text-white shadow-lg shadow-red-950/40 hover:brightness-110 transition cursor-pointer disabled:opacity-45 disabled:cursor-not-allowed"
            >
              <span>Tiếp tục: Chọn Combo &amp; Chốt vé</span>
              <ArrowRight className="w-4 h-4" />
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}