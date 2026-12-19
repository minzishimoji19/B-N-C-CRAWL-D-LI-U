import React, { useEffect, useMemo, useRef, useState } from 'react';
import { Calendar, ChevronLeft, ChevronRight, Clock, Film, MapPin, Ticket } from 'lucide-react';
import { fetchAvailableShowtimeDates, fetchShowtimes } from '../services/cinemaApi';
import ApiStatusBadge from './ApiStatusBadge';

const LANGUAGE_ORDER = [
  'Phụ đề Việt',
  'Phụ đề Anh',
  'Lồng tiếng',
  'Thuyết minh',
  'Phụ đề Việt & Anh',
  'Lồng tiếng • Phụ đề Anh',
];

const LANGUAGE_BADGE_STYLES = {
  'Phụ đề Việt': 'bg-white/10 text-zinc-200 border-white/10',
  'Phụ đề Anh': 'bg-sky-500/15 text-sky-300 border-sky-500/30',
  'Lồng tiếng': 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30',
  'Thuyết minh': 'bg-cyan-500/15 text-cyan-300 border-cyan-500/30',
  'Phụ đề Việt & Anh': 'bg-violet-500/15 text-violet-300 border-violet-500/30',
  'Lồng tiếng • Phụ đề Anh': 'bg-teal-500/15 text-teal-300 border-teal-500/30',
};

const VARIANT_BADGE_STYLES = {
  Sweetbox: 'bg-pink-500/20 text-pink-200 border-pink-400/35',
  'INFINITY VISION': 'bg-cyan-500/20 text-cyan-200 border-cyan-400/35',
  'Infinity Vision': 'bg-cyan-500/20 text-cyan-200 border-cyan-400/35',
  'Cine Suite': 'bg-violet-500/20 text-violet-200 border-violet-400/35',
};

function getVariantBadgeStyle(variant) {
  return (
    VARIANT_BADGE_STYLES[variant] || 'bg-violet-500/20 text-violet-200 border-violet-400/35'
  );
}

function getGroupDotColor(group) {
  if (group?.roomVariant === 'Sweetbox') return 'bg-pink-400';
  if (
    group?.roomVariant === 'INFINITY VISION' ||
    group?.roomVariant === 'Infinity Vision'
  ) {
    return 'bg-cyan-400';
  }
  if (group?.roomVariant) return 'bg-violet-400';
  switch (group?.languageType) {
    case 'Lồng tiếng':
      return 'bg-emerald-400';
    case 'Thuyết minh':
      return 'bg-cyan-400';
    case 'Phụ đề Anh':
      return 'bg-sky-400';
    case 'Phụ đề Việt & Anh':
    case 'Lồng tiếng • Phụ đề Anh':
      return 'bg-teal-400';
    default:
      return 'bg-amber-400';
  }
}

function getLocalDateKey(date) {
  const y = date.getFullYear();
  const m = String(date.getMonth() + 1).padStart(2, '0');
  const d = String(date.getDate()).padStart(2, '0');
  return `${y}-${m}-${d}`;
}

function formatDatePillMeta(dateKey) {
  const weekdayNames = ['CN', 'T2', 'T3', 'T4', 'T5', 'T6', 'T7'];
  const [y, m, d] = String(dateKey || '').split('-').map(Number);
  const dateObj = new Date(y || 2026, (m || 1) - 1, d || 1);
  const now = new Date();
  const today = new Date(now.getFullYear(), now.getMonth(), now.getDate());
  const diffDays = Math.round((dateObj.getTime() - today.getTime()) / 86400000);
  const dd = String(dateObj.getDate()).padStart(2, '0');
  const mm = String(dateObj.getMonth() + 1).padStart(2, '0');

  return {
    id: dateKey,
    label:
      diffDays === 0 ? 'Hôm nay' : diffDays === 1 ? 'Ngày mai' : weekdayNames[dateObj.getDay()],
    dateLabel: `${dd}/${mm}`,
  };
}

function isPastShowtimeToday(dateKey, startTime) {
  const now = new Date();
  const todayKey = getLocalDateKey(now);
  if (dateKey !== todayKey) return false;
  const [hh, mm] = String(startTime || '00:00').split(':').map(Number);
  const slotMinutes = (hh || 0) * 60 + (mm || 0);
  const nowMinutes = now.getHours() * 60 + now.getMinutes();
  return slotMinutes <= nowMinutes;
}

export default function StepShowtime({
  cinema,
  movie,
  selectedDate,
  onSelectDate,
  selectedShowtime,
  onSelectShowtime,
  apiStatus,
  isRetryingApi = false,
  onRetryApi,
  apiRefreshNonce = 0,
}) {
  const dateScrollRef = useRef(null);
  const [availableDates, setAvailableDates] = useState([]);
  const [excludedFormats, setExcludedFormats] = useState([]);
  const [isLoadingDates, setIsLoadingDates] = useState(false);

  const dates = useMemo(
    () => availableDates.map((d) => formatDatePillMeta(d.id)),
    [availableDates]
  );

  const activeDate = useMemo(() => {
    if (dates.length === 0) return null;
    if (selectedDate && dates.some((d) => d.id === selectedDate)) return selectedDate;
    return dates[0].id;
  }, [selectedDate, dates]);

  const [showtimes, setShowtimes] = useState([]);
  const [isLoading, setIsLoading] = useState(false);
  const [error, setError] = useState('');
  const [languageFilter, setLanguageFilter] = useState('ALL');

  useEffect(() => {
    let cancelled = false;
    if (!movie?.id || !cinema?.id) {
      setAvailableDates([]);
      return undefined;
    }

    setIsLoadingDates(true);
    setExcludedFormats([]);
    setLanguageFilter('ALL');
    setShowtimes([]);
    fetchAvailableShowtimeDates({
      movieId: movie.id,
      movieSku: movie.sku,
      movieTitle: movie.title,
      cinemaId: cinema.id,
      cinemaName: cinema.name,
    })
      .then((res) => {
        if (!cancelled) {
          setAvailableDates(res?.dates || []);
          setExcludedFormats(res?.excludedFormats || []);
        }
      })
      .catch(() => {
        if (!cancelled) {
          setAvailableDates([]);
          setExcludedFormats([]);
        }
      })
      .finally(() => {
        if (!cancelled) setIsLoadingDates(false);
      });

    return () => {
      cancelled = true;
    };
  }, [movie?.id, movie?.sku, movie?.title, cinema?.id, cinema?.name, apiRefreshNonce]);

  useEffect(() => {
    if (dates.length > 0 && (!selectedDate || !dates.some((d) => d.id === selectedDate))) {
      onSelectDate(dates[0].id);
    }
  }, [selectedDate, dates, onSelectDate]);

  const scrollDateBar = (dir) => {
    if (!dateScrollRef.current) return;
    dateScrollRef.current.scrollBy({ left: dir * 240, behavior: 'smooth' });
  };

  useEffect(() => {
    let cancelled = false;
    if (!movie?.id || !cinema?.id || !activeDate) {
      setShowtimes([]);
      return undefined;
    }

    setIsLoading(true);
    setError('');
    setLanguageFilter('ALL');

    fetchShowtimes({
      movieId: movie.id,
      movieSku: movie.sku,
      movieTitle: movie.title,
      cinemaId: cinema.id,
      cinemaName: cinema.name,
      date: activeDate,
    })
      .then((data) => {
        if (!cancelled) {
          setShowtimes(data || []);
        }
      })
      .catch((err) => {
        if (!cancelled) {
          setError(err?.message || 'Không thể tải danh sách suất chiếu');
          setShowtimes([]);
        }
      })
      .finally(() => {
        if (!cancelled) setIsLoading(false);
      });

    return () => {
      cancelled = true;
    };
  }, [movie?.id, movie?.sku, movie?.title, cinema?.id, cinema?.name, activeDate, apiRefreshNonce]);

  const availableLanguages = useMemo(() => {
    const set = new Set();
    showtimes.forEach((s) => {
      if (s.languageType) set.add(s.languageType);
    });
    return Array.from(set).sort((a, b) => {
      const ia = LANGUAGE_ORDER.indexOf(a);
      const ib = LANGUAGE_ORDER.indexOf(b);
      if (ia !== -1 && ib !== -1) return ia - ib;
      if (ia !== -1) return -1;
      if (ib !== -1) return 1;
      return a.localeCompare(b);
    });
  }, [showtimes]);

  const availableVariantLabels = useMemo(() => {
    const set = new Set();
    showtimes.forEach((s) => {
      if (s.formatLabel && s.formatLabel !== '2D') set.add(s.formatLabel);
    });
    return Array.from(set);
  }, [showtimes]);

  const showLanguageFilter = availableLanguages.length > 1;

  const filteredShowtimes = useMemo(() => {
    if (languageFilter === 'ALL' || !showLanguageFilter) return showtimes;
    return showtimes.filter((s) => s.languageType === languageFilter);
  }, [showtimes, languageFilter, showLanguageFilter]);

  const groupedShowtimes = useMemo(() => {
    const groupsMap = new Map();

    filteredShowtimes.forEach((st) => {
      const languageType = st.languageType || 'Phụ đề Việt';
      const roomVariant = st.roomVariant || st.groupBadge || null;
      const key = st.groupKey || `${roomVariant || 'STANDARD_2D'}__${languageType}`;

      if (!groupsMap.has(key)) {
        groupsMap.set(key, {
          key,
          title: st.groupTitle || `2D ${languageType}`,
          roomVariant,
          languageType,
          formatLabel: st.formatLabel || '2D',
          items: [],
        });
      }
      groupsMap.get(key).items.push(st);
    });

    const groups = Array.from(groupsMap.values());
    groups.forEach((group) => {
      group.items.sort((a, b) => String(a.startTime).localeCompare(String(b.startTime)));
    });

    groups.sort((a, b) => {
      const aHasVariant = a.roomVariant ? 1 : 0;
      const bHasVariant = b.roomVariant ? 1 : 0;
      if (aHasVariant !== bHasVariant) return aHasVariant - bHasVariant;

      const ia = LANGUAGE_ORDER.indexOf(a.languageType);
      const ib = LANGUAGE_ORDER.indexOf(b.languageType);
      if (ia !== -1 && ib !== -1 && ia !== ib) return ia - ib;
      if (ia !== -1 && ib === -1) return -1;
      if (ia === -1 && ib !== -1) return 1;

      if (a.roomVariant && b.roomVariant) {
        return a.roomVariant.localeCompare(b.roomVariant);
      }
      return a.title.localeCompare(b.title);
    });

    return groups;
  }, [filteredShowtimes]);

  return (
    <div className="space-y-5">
      {/* Pill ngữ cảnh Phim + Rạp đã chọn */}
      {(movie || cinema) && (
        <div className="flex flex-wrap items-center gap-2">
          {movie && (
            <div className="inline-flex items-center gap-1.5 rounded-lg bg-white/5 border border-white/10 px-3 py-1.5 text-xs text-zinc-200">
              <Film className="w-3.5 h-3.5 text-red-400" />
              <span className="font-semibold truncate max-w-[180px]">{movie.title}</span>
            </div>
          )}
          {cinema && (
            <div className="inline-flex items-center gap-1.5 rounded-lg bg-white/5 border border-white/10 px-3 py-1.5 text-xs text-zinc-200">
              <MapPin className="w-3.5 h-3.5 text-amber-400" />
              <span className="font-medium truncate max-w-[200px]">{cinema.name}</span>
            </div>
          )}
        </div>
      )}

      {apiStatus && (
        <ApiStatusBadge
          apiStatus={apiStatus}
          isRetrying={isRetryingApi}
          onRetry={onRetryApi}
          compact
        />
      )}

      {/* Thanh chọn ngày đặt vé (mở khóa toàn bộ ngày CGV mở bán) */}
      <div className="rounded-2xl border border-white/10 bg-[#14141c] p-4 sm:p-5">
        <div className="flex items-center justify-between gap-2 mb-3">
          <div className="flex items-center gap-2 text-sm font-semibold text-zinc-200">
            <Calendar className="w-4 h-4 text-red-400" />
            <span>Chọn ngày xem phim</span>
          </div>

          {dates.length > 7 && (
            <div className="flex items-center gap-1">
              <button
                type="button"
                aria-label="Cuộn ngày sang trái"
                onClick={() => scrollDateBar(-1)}
                className="rounded-lg border border-white/10 bg-white/5 p-1 text-zinc-300 hover:bg-white/10 hover:text-white cursor-pointer"
              >
                <ChevronLeft className="w-4 h-4" />
              </button>
              <button
                type="button"
                aria-label="Cuộn ngày sang phải"
                onClick={() => scrollDateBar(1)}
                className="rounded-lg border border-white/10 bg-white/5 p-1 text-zinc-300 hover:bg-white/10 hover:text-white cursor-pointer"
              >
                <ChevronRight className="w-4 h-4" />
              </button>
            </div>
          )}
        </div>

        {isLoadingDates ? (
          <div className="grid grid-cols-4 sm:grid-cols-7 gap-2.5">
            {Array.from({ length: 7 }).map((_, idx) => (
              <div
                key={idx}
                className="h-[58px] rounded-xl bg-white/5 border border-white/5 animate-pulse"
              />
            ))}
          </div>
        ) : dates.length === 0 ? (
          <div className="rounded-xl border border-white/10 bg-white/[0.02] px-4 py-3 text-xs text-zinc-400">
            {excludedFormats.length > 0
              ? `Phim này tại rạp chỉ có định dạng không áp dụng vé 2D ưu đãi (${excludedFormats.join(', ')}).`
              : 'Hiện chưa có ngày mở bán suất chiếu 2D phù hợp cho phim này tại rạp đã chọn.'}
          </div>
        ) : (
          <div
            ref={dateScrollRef}
            className={
              dates.length > 7
                ? 'no-scrollbar flex gap-2.5 overflow-x-auto scroll-smooth pb-0.5'
                : 'grid grid-cols-4 sm:grid-cols-7 gap-2.5'
            }
          >
            {dates.map((dateObj) => {
              const isSelected = activeDate === dateObj.id;
              return (
                <button
                  key={dateObj.id}
                  type="button"
                  onClick={() => onSelectDate(dateObj.id)}
                  className={`rounded-xl px-2.5 py-2.5 text-center border transition-all cursor-pointer ${
                    dates.length > 7 ? 'min-w-[84px] sm:min-w-[92px] shrink-0' : ''
                  } ${
                    isSelected
                      ? 'bg-red-600/20 border-red-500 text-white shadow-md shadow-red-950/30'
                      : 'bg-white/[0.03] border-white/10 text-zinc-400 hover:border-white/25 hover:text-white'
                  }`}
                >
                  <div className="text-[11px] font-medium opacity-85">{dateObj.label}</div>
                  <div className="text-sm font-bold mt-0.5">{dateObj.dateLabel}</div>
                </button>
              );
            })}
          </div>
        )}
      </div>

      {/* Danh sách suất chiếu 2D */}
      <div className="rounded-2xl border border-white/10 bg-[#14141c] p-4 sm:p-5 space-y-4">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
          <div className="flex items-center gap-2">
            <Clock className="w-4 h-4 text-amber-400" />
            <span className="text-sm font-semibold text-white">Khung giờ chiếu</span>
          </div>

          {/* Bộ lọc ngôn ngữ động theo danh sách suất chiếu thực tế */}
          {showLanguageFilter && (
            <div className="inline-flex flex-wrap items-center gap-1 rounded-xl bg-black/40 border border-white/10 p-1 self-start sm:self-auto">
              {[
                { id: 'ALL', label: 'Tất cả' },
                ...availableLanguages.map((lang) => ({ id: lang, label: lang })),
              ].map((opt) => (
                <button
                  key={opt.id}
                  type="button"
                  onClick={() => setLanguageFilter(opt.id)}
                  className={`px-2.5 py-1 rounded-lg text-xs font-semibold transition-all cursor-pointer ${
                    languageFilter === opt.id
                      ? 'bg-amber-400 text-zinc-950'
                      : 'text-zinc-400 hover:text-white'
                  }`}
                >
                  {opt.label}
                </button>
              ))}
            </div>
          )}
        </div>

        {/* Loading skeleton */}
        {isLoading && (
          <div className="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 gap-3">
            {Array.from({ length: 8 }).map((_, idx) => (
              <div
                key={idx}
                className="h-24 rounded-xl bg-white/5 border border-white/5 animate-pulse"
              />
            ))}
          </div>
        )}

        {/* Error state */}
        {!isLoading && error && (
          <div className="rounded-xl border border-red-500/30 bg-red-950/20 p-4 text-sm text-red-300">
            {error}
          </div>
        )}

        {/* Empty state */}
        {!isLoading && !error && filteredShowtimes.length === 0 && (
          <div className="rounded-xl border border-white/10 bg-white/[0.02] p-8 text-center">
            <Ticket className="w-8 h-8 text-zinc-500 mx-auto mb-2" />
            <p className="text-sm font-semibold text-zinc-200">
              Không có suất chiếu 2D phù hợp trong ngày này
            </p>
            <p className="text-xs text-zinc-400 mt-1">
              Vui lòng chọn ngày khác hoặc đổi bộ lọc ngôn ngữ.
            </p>
          </div>
        )}

        {/* Danh sách suất chiếu 2D gom nhóm theo đúng loại giống CGV */}
        {!isLoading && !error && groupedShowtimes.length > 0 && (
          <div className="space-y-5">
            {groupedShowtimes.map((group, groupIdx) => (
              <div
                key={group.key}
                className={groupIdx > 0 ? 'pt-4 border-t border-white/10' : ''}
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className={`w-2.5 h-2.5 rounded-full ${getGroupDotColor(group)}`} />
                    <h3 className="text-sm font-bold text-white">{group.title}</h3>
                    {group.roomVariant && (
                      <span
                        className={`inline-flex items-center rounded-md border px-2 py-0.5 text-[11px] font-bold ${getVariantBadgeStyle(group.roomVariant)}`}
                      >
                        {group.roomVariant}
                      </span>
                    )}
                  </div>
                  <span className="text-xs font-medium text-zinc-400">
                    {group.items.length} suất
                  </span>
                </div>

                <div className="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 gap-3 mt-3">
                  {group.items.map((st) => {
                    const isPast = isPastShowtimeToday(st.date, st.startTime);
                    const hasRealtimeCount =
                      st.availableSeats != null && Number.isFinite(st.availableSeats);
                    const isSoldOut = hasRealtimeCount && st.availableSeats <= 0;
                    const isDisabled = isPast || isSoldOut;
                    const ratio =
                      hasRealtimeCount && st.totalSeats > 0
                        ? st.availableSeats / st.totalSeats
                        : 1;
                    const isSelected = selectedShowtime?.id === st.id;

                    let dotColor = 'bg-emerald-400';
                    let statusText = hasRealtimeCount ? `Còn ${st.availableSeats} ghế` : '';
                    if (isPast) {
                      dotColor = 'bg-zinc-600';
                      statusText = 'Đã chiếu';
                    } else if (isSoldOut) {
                      dotColor = 'bg-zinc-600';
                      statusText = 'Hết vé';
                    } else if (hasRealtimeCount && ratio <= 0.2) {
                      dotColor = 'bg-amber-400';
                      statusText = `Sắp hết (${st.availableSeats})`;
                    }

                    return (
                      <button
                        key={st.id}
                        type="button"
                        disabled={isDisabled}
                        onClick={() => onSelectShowtime(st)}
                        className={`relative rounded-xl border p-3 text-left transition-all ${
                          isDisabled
                            ? 'bg-white/[0.02] border-white/5 opacity-50 cursor-not-allowed'
                            : isSelected
                            ? 'bg-gradient-to-br from-red-600/25 to-amber-500/15 border-amber-400 shadow-lg shadow-amber-950/20 cursor-pointer'
                            : 'bg-white/[0.03] border-white/10 hover:border-amber-400/50 hover:bg-white/[0.06] cursor-pointer'
                        }`}
                      >
                        <div className="flex items-center justify-between gap-1">
                          <span className="text-lg font-extrabold tracking-tight text-white">
                            {st.startTime}
                          </span>
                          <span className="text-[10px] font-semibold px-1.5 py-0.5 rounded bg-white/10 text-zinc-300">
                            {st.roomName}
                          </span>
                        </div>

                        <div className="mt-2 flex items-center justify-between gap-1.5">
                          {st.roomVariant ? (
                            <span
                              className={`text-[10px] font-bold px-1.5 py-0.5 rounded border ${getVariantBadgeStyle(st.roomVariant)}`}
                            >
                              {st.roomVariant}
                            </span>
                          ) : (
                            <span
                              className={`text-[10px] font-semibold px-1.5 py-0.5 rounded border ${
                                LANGUAGE_BADGE_STYLES[st.languageType] ||
                                'bg-white/10 text-zinc-200 border-white/10'
                              }`}
                            >
                              {st.languageType}
                            </span>
                          )}
                          {(hasRealtimeCount || isPast) && (
                            <span className="inline-flex items-center gap-1 text-[10px] text-zinc-300">
                              <span className={`w-1.5 h-1.5 rounded-full ${dotColor}`} />
                              {statusText}
                            </span>
                          )}
                        </div>
                      </button>
                    );
                  })}
                </div>
              </div>
            ))}
          </div>
        )}

        {/* Chú thích trạng thái chỗ trống — chỉ hiện khi API có trả số ghế thực */}
        {filteredShowtimes.some(
          (st) => st.availableSeats != null && Number.isFinite(st.availableSeats)
        ) && (
          <div className="pt-2 border-t border-white/5 flex flex-wrap items-center gap-4 text-[11px] text-zinc-400">
            <span className="inline-flex items-center gap-1.5">
              <span className="w-2 h-2 rounded-full bg-emerald-400" />
              Còn nhiều ghế (&gt;20%)
            </span>
            <span className="inline-flex items-center gap-1.5">
              <span className="w-2 h-2 rounded-full bg-amber-400" />
              Sắp hết (1–20%)
            </span>
            <span className="inline-flex items-center gap-1.5">
              <span className="w-2 h-2 rounded-full bg-zinc-600" />
              Hết vé / Đã chiếu
            </span>
          </div>
        )}
      </div>
    </div>
  );
}
