import React, { useEffect, useMemo, useState } from 'react';
import {
  CheckCircle2,
  ChevronDown,
  Film,
  MapPin,
  Search,
  X,
} from 'lucide-react';
import {
  CITIES,
  MAJOR_CITY_IDS,
  getShowtimesForCinema,
  getShowtimesForCinemaMovie,
  normalizeVietnamese,
} from '../data/cgvNationwideData';
import { computeCinemaHeat } from '../utils/cinemaHeat';
import { fetchCinemaFormatTagsBatch, mergeCinemaFormatTags } from '../services/cinemaApi';

const INITIAL_VISIBLE_COUNT = 6;
const MAX_VISIBLE_DISTRICTS = 5;

function getCinemaTagStyle(tag) {
  switch (tag) {
    case 'INFINITY VISION':
    case 'Infinity Vision':
      return 'border-cyan-400/35 bg-cyan-500/15 text-cyan-200';
    case 'Cine Suite':
      return 'border-violet-400/35 bg-violet-500/15 text-violet-200';
    case '2D Lồng tiếng':
      return 'border-emerald-400/35 bg-emerald-500/15 text-emerald-200';
    case '2D Phụ đề Anh':
      return 'border-sky-400/35 bg-sky-500/15 text-sky-200';
    case '2D Thuyết minh':
      return 'border-cyan-400/35 bg-cyan-500/15 text-cyan-200';
    default:
      return 'border-cgv-gold/40 bg-cgv-gold/10 text-cgv-gold';
  }
}

export default function StepCinema({
  cinemas,
  selectedCinema,
  onSelectCinema,
  selectedMovie = null,
  showtimeCountsByCinema = null,
  formatTagsByCinema = null,
}) {
  const [selectedCityId, setSelectedCityId] = useState('ha-noi');
  const [districtFilter, setDistrictFilter] = useState('Tất cả');
  const [searchQuery, setSearchQuery] = useState('');
  const [showAllInCity, setShowAllInCity] = useState(false);
  const [hydratedCinemaTags, setHydratedCinemaTags] = useState(() => new Map());

  const heatContext = selectedMovie ? 'selected_movie' : 'all_movies';

  // Đếm số rạp khả dụng theo từng tỉnh/thành (tự động co giãn khi lọc theo phim)
  const cityCounts = useMemo(() => {
    const counts = new Map();
    cinemas.forEach((c) => {
      counts.set(c.cityId, (counts.get(c.cityId) || 0) + 1);
    });
    return counts;
  }, [cinemas]);

  const majorCities = useMemo(
    () => CITIES.filter((c) => MAJOR_CITY_IDS.includes(c.id)),
    []
  );

  const otherCities = useMemo(
    () => CITIES.filter((c) => !MAJOR_CITY_IDS.includes(c.id)),
    []
  );

  // Đảm bảo tỉnh đang chọn luôn có ít nhất 1 rạp khả dụng khi lọc chéo theo phim
  useEffect(() => {
    if (cinemas.length === 0) return;
    if (!cityCounts.get(selectedCityId)) {
      const firstAvailable = CITIES.find((c) => (cityCounts.get(c.id) || 0) > 0);
      if (firstAvailable) {
        setSelectedCityId(firstAvailable.id);
        setDistrictFilter('Tất cả');
        setShowAllInCity(false);
      }
    }
  }, [cinemas.length, cityCounts, selectedCityId]);

  const activeCity = useMemo(
    () => CITIES.find((c) => c.id === selectedCityId) || CITIES[0],
    [selectedCityId]
  );

  const isSearching = Boolean(normalizeVietnamese(searchQuery));
  const showDistrictFilter =
    !isSearching && (selectedCityId === 'ha-noi' || selectedCityId === 'ho-chi-minh');

  const uniqueDistricts = useMemo(() => {
    if (!showDistrictFilter) return [];
    const cityCinemas = cinemas.filter((c) => c.cityId === selectedCityId);
    return Array.from(new Set(cityCinemas.map((c) => c.district).filter(Boolean)));
  }, [cinemas, selectedCityId, showDistrictFilter]);

  const primaryDistricts = useMemo(
    () => ['Tất cả', ...uniqueDistricts.slice(0, MAX_VISIBLE_DISTRICTS)],
    [uniqueDistricts]
  );

  const otherDistricts = useMemo(
    () => uniqueDistricts.slice(MAX_VISIBLE_DISTRICTS),
    [uniqueDistricts]
  );

  const isOtherDistrictSelected = otherDistricts.includes(districtFilter);

  const matchingCinemas = useMemo(() => {
    const q = normalizeVietnamese(searchQuery);
    if (q) {
      // Tìm kiếm không dấu xuyên suốt toàn bộ danh sách rạp khả dụng
      return cinemas.filter(
        (c) =>
          normalizeVietnamese(c.name).includes(q) ||
          normalizeVietnamese(c.district).includes(q) ||
          normalizeVietnamese(c.cityName).includes(q) ||
          normalizeVietnamese(c.address).includes(q)
      );
    }

    const byCity = cinemas.filter((c) => c.cityId === selectedCityId);
    if (showDistrictFilter && districtFilter !== 'Tất cả') {
      return byCity.filter((c) => c.district === districtFilter);
    }
    return byCity;
  }, [cinemas, searchQuery, selectedCityId, showDistrictFilter, districtFilter]);

  const sortedCinemasWithHeat = useMemo(() => {
    const hasLiveCounts =
      showtimeCountsByCinema &&
      (showtimeCountsByCinema instanceof Map
        ? showtimeCountsByCinema.size > 0
        : Object.keys(showtimeCountsByCinema).length > 0);

    const rawCounts = matchingCinemas.map((c) => {
      if (hasLiveCounts) {
        const liveCount =
          showtimeCountsByCinema instanceof Map
            ? showtimeCountsByCinema.get(c.id) || 0
            : showtimeCountsByCinema[c.id] || 0;
        return { cinema: c, times: liveCount, count: liveCount };
      }
      const times = selectedMovie
        ? getShowtimesForCinemaMovie(c.id, selectedMovie.id)
        : getShowtimesForCinema(c.id);
      return { cinema: c, times, count: times.length };
    });

    const contextPoolCounts = rawCounts.map((item) => item.count);
    return rawCounts.map((item) => ({
      cinema: item.cinema,
      heat: computeCinemaHeat({
        cinema: item.cinema,
        showtimesForCinema: item.times,
        contextPoolCounts,
        context: heatContext,
      }),
    }));
  }, [matchingCinemas, selectedMovie, showtimeCountsByCinema, heatContext]);

  const visibleCinemas = useMemo(() => {
    if (isSearching || showAllInCity) return sortedCinemasWithHeat;
    return sortedCinemasWithHeat.slice(0, INITIAL_VISIBLE_COUNT);
  }, [sortedCinemasWithHeat, isSearching, showAllInCity]);

  const remainingCount = Math.max(0, sortedCinemasWithHeat.length - visibleCinemas.length);

  // Khi đang ở chế độ Đặt theo Rạp (chưa chọn phim): tổng hợp thêm tag định dạng 2D thật từ suất chiếu của các rạp đang hiển thị
  useEffect(() => {
    if (selectedMovie || visibleCinemas.length === 0) return undefined;
    let cancelled = false;
    const ids = visibleCinemas
      .map(({ cinema }) => cinema.id)
      .filter((id) => !hydratedCinemaTags.has(String(id)));
    if (ids.length === 0) return undefined;

    const d = new Date();
    const todayKey = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(
      d.getDate()
    ).padStart(2, '0')}`;

    fetchCinemaFormatTagsBatch(ids, todayKey)
      .then((batchMap) => {
        if (cancelled || !batchMap || batchMap.size === 0) return;
        setHydratedCinemaTags((prev) => {
          const next = new Map(prev);
          batchMap.forEach((tags, cid) => next.set(String(cid), tags));
          return next;
        });
      })
      .catch(() => {
        // Giữ baseFormatTags từ specials[]
      });

    return () => {
      cancelled = true;
    };
  }, [selectedMovie, visibleCinemas, hydratedCinemaTags]);

  const handleSelectCity = (cityId) => {
    setSelectedCityId(cityId);
    setDistrictFilter('Tất cả');
    setShowAllInCity(false);
    setSearchQuery('');
  };

  const isOtherCitySelected = otherCities.some((c) => c.id === selectedCityId);

  return (
    <div className="animate-step-in space-y-4">
      {/* Thanh tìm kiếm tiếng Việt không dấu */}
      <div className="relative">
        <Search className="pointer-events-none absolute left-3.5 top-1/2 h-4 w-4 -translate-y-1/2 text-zinc-500" />
        <input
          type="text"
          value={searchQuery}
          onChange={(e) => setSearchQuery(e.target.value)}
          placeholder='Tìm nhanh tên rạp, quận hoặc tỉnh thành (vd: "ba trieu", "landmark", "quy nhon")...'
          className="w-full rounded-2xl border border-white/15 bg-cinema-surface py-2.5 pl-10 pr-10 text-sm text-white placeholder-zinc-500 outline-none transition focus:border-cgv-gold"
        />
        {searchQuery && (
          <button
            type="button"
            aria-label="Xóa từ khóa tìm rạp"
            onClick={() => setSearchQuery('')}
            className="absolute right-3 top-1/2 -translate-y-1/2 rounded-full bg-white/10 p-1 text-zinc-300 hover:bg-white/20 hover:text-white"
          >
            <X className="h-3.5 w-3.5" />
          </button>
        )}
      </div>

      {/* Thanh chọn 6 thành phố lớn + Dropdown 26 tỉnh khác */}
      <div className="flex flex-wrap items-center gap-2">
        {majorCities.map((city) => {
          const count = cityCounts.get(city.id) || 0;
          const active = !isSearching && selectedCityId === city.id;
          return (
            <button
              key={city.id}
              type="button"
              disabled={count === 0}
              onClick={() => handleSelectCity(city.id)}
              className={`inline-flex items-center gap-1.5 rounded-full px-3.5 py-1.5 text-xs font-bold transition ${
                count === 0
                  ? 'cursor-not-allowed border border-white/5 bg-white/5 text-zinc-600'
                  : active
                    ? 'bg-cgv-red text-white shadow-md shadow-cgv-red/30'
                    : 'border border-white/10 bg-cinema-surface text-zinc-200 hover:border-white/25'
              }`}
            >
              <span>{city.name}</span>
            </button>
          );
        })}

        {/* Dropdown 26 tỉnh thành khác */}
        <div className="relative">
          <select
            aria-label="Chọn tỉnh thành khác"
            value={isOtherCitySelected && !isSearching ? selectedCityId : ''}
            onChange={(e) => {
              if (e.target.value) handleSelectCity(e.target.value);
            }}
            className={`appearance-none rounded-full border py-1.5 pl-3.5 pr-8 text-xs font-bold outline-none transition ${
              isOtherCitySelected && !isSearching
                ? 'border-cgv-gold bg-cgv-gold text-black'
                : 'border-white/15 bg-cinema-surface text-zinc-200 hover:border-white/30'
            }`}
          >
            <option value="" className="bg-cinema-bg text-zinc-300">
              Tỉnh khác ({otherCities.length} tỉnh)
            </option>
            {otherCities.map((city) => {
              const count = cityCounts.get(city.id) || 0;
              return (
                <option
                  key={city.id}
                  value={city.id}
                  disabled={count === 0}
                  className="bg-cinema-bg text-white"
                >
                  {city.name}
                </option>
              );
            })}
          </select>
          <ChevronDown
            className={`pointer-events-none absolute right-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 ${
              isOtherCitySelected && !isSearching ? 'text-black' : 'text-zinc-400'
            }`}
          />
        </div>
      </div>

      {/* Bộ lọc quận phụ cho Hà Nội & TP. Hồ Chí Minh (gọn như Tỉnh/Thành) */}
      {showDistrictFilter && (
        <div className="flex flex-wrap items-center gap-1.5">
          {primaryDistricts.map((district) => {
            const active = districtFilter === district;
            return (
              <button
                key={district}
                type="button"
                onClick={() => {
                  setDistrictFilter(district);
                  setShowAllInCity(false);
                }}
                className={`rounded-xl px-3 py-1 text-[11px] font-semibold transition ${
                  active
                    ? 'bg-cgv-gold text-black'
                    : 'border border-white/10 bg-black/30 text-zinc-300 hover:border-white/25'
                }`}
              >
                {district}
              </button>
            );
          })}

          {otherDistricts.length > 0 && (
            <div className="relative">
              <select
                aria-label="Chọn quận huyện khác"
                value={isOtherDistrictSelected ? districtFilter : ''}
                onChange={(e) => {
                  if (e.target.value) {
                    setDistrictFilter(e.target.value);
                    setShowAllInCity(false);
                  }
                }}
                className={`appearance-none rounded-xl border py-1 pl-3 pr-7 text-[11px] font-semibold outline-none transition ${
                  isOtherDistrictSelected
                    ? 'border-cgv-gold bg-cgv-gold text-black'
                    : 'border-white/10 bg-black/30 text-zinc-300 hover:border-white/25'
                }`}
              >
                <option value="" className="bg-cinema-bg text-zinc-300">
                  Quận/Huyện khác ({otherDistricts.length})
                </option>
                {otherDistricts.map((district) => (
                  <option key={district} value={district} className="bg-cinema-bg text-white">
                    {district}
                  </option>
                ))}
              </select>
              <ChevronDown
                className={`pointer-events-none absolute right-2 top-1/2 h-3 w-3 -translate-y-1/2 ${
                  isOtherDistrictSelected ? 'text-black' : 'text-zinc-400'
                }`}
              />
            </div>
          )}
        </div>
      )}

      {/* Thanh trạng thái gọn */}
      <div className="text-xs text-zinc-400">
        {isSearching ? (
          <span>
            Tìm thấy <strong className="text-cgv-gold">{matchingCinemas.length}</strong> cụm rạp khớp với &ldquo;{searchQuery}&rdquo;
          </span>
        ) : (
          <span>
            Hiển thị <strong className="text-white">{visibleCinemas.length}</strong> / {matchingCinemas.length} rạp tại {activeCity?.name}
          </span>
        )}
      </div>

      {/* Danh sách rạp */}
      {visibleCinemas.length === 0 ? (
        <div className="rounded-2xl border border-white/10 bg-cinema-surface p-8 text-center text-sm text-zinc-400">
          Không tìm thấy cụm rạp phù hợp. Thử xóa từ khóa hoặc chọn tỉnh/thành khác.
        </div>
      ) : (
        <>
          <div className="grid grid-cols-1 gap-3.5 md:grid-cols-2">
            {visibleCinemas.map(({ cinema, heat }) => {
              const isSelected = selectedCinema?.id === cinema.id;
              return (
                <button
                  key={cinema.id}
                  type="button"
                  onClick={() => onSelectCinema(cinema)}
                  className={`group relative flex flex-col justify-between rounded-2xl border p-4 text-left transition active:scale-[0.99] ${
                    isSelected
                      ? 'border-cgv-gold bg-gradient-to-br from-cgv-red/15 via-cinema-surface to-cinema-surface shadow-lg shadow-cgv-gold/10'
                      : 'border-white/10 bg-cinema-surface hover:border-white/25'
                  }`}
                >
                  <div>
                    <div className="flex items-start justify-between gap-2">
                      <h3 className="text-base font-bold text-white sm:text-lg">
                        {cinema.name}
                      </h3>
                      {isSelected && <CheckCircle2 className="h-5 w-5 shrink-0 text-cgv-gold" />}
                    </div>

                    <p className="mt-1.5 flex items-start gap-1.5 text-xs leading-relaxed text-zinc-400">
                      <MapPin className="mt-0.5 h-3.5 w-3.5 shrink-0 text-zinc-500" />
                      <span>{cinema.address}</span>
                    </p>
                  </div>

                  <div className="mt-3.5 flex items-center justify-between gap-2 border-t border-white/10 pt-2.5">
                    {heat.countText ? (
                      <span className="inline-flex shrink-0 items-center gap-1.5 text-[11px] font-medium text-zinc-300">
                        <Film className="h-3 w-3 text-cgv-gold" />
                        {heat.countText}
                      </span>
                    ) : null}
                    {(() => {
                      let tags = [];
                      if (selectedMovie) {
                        const propLiveTags =
                          formatTagsByCinema instanceof Map
                            ? formatTagsByCinema.get(cinema.id)
                            : formatTagsByCinema?.[cinema.id];
                        tags = Array.isArray(propLiveTags)
                          ? propLiveTags.filter((t) => !/^sweet\s*box$/i.test(t))
                          : [];
                      } else {
                        const hydratedTags = hydratedCinemaTags.get(String(cinema.id));
                        const baseTags =
                          Array.isArray(cinema.baseFormatTags) && cinema.baseFormatTags.length > 0
                            ? cinema.baseFormatTags
                            : [
                                '2D',
                                ...(cinema.hasInfinityVision ? ['INFINITY VISION'] : []),
                              ];
                        const mergedTags = mergeCinemaFormatTags(baseTags, hydratedTags).filter(
                          (t) => !/^sweet\s*box$/i.test(t)
                        );
                        tags = mergedTags.length > 0 ? mergedTags : ['2D'];
                      }

                      if (tags.length === 0) return null;

                      return (
                        <div className="ml-auto flex flex-wrap items-center justify-end gap-1">
                          {tags.map((tag) => (
                            <span
                              key={tag}
                              className={`rounded-md border px-1.5 py-0.5 text-[10px] font-bold ${getCinemaTagStyle(tag)}`}
                            >
                              {tag}
                            </span>
                          ))}
                        </div>
                      );
                    })()}
                  </div>
                </button>
              );
            })}
          </div>

          {remainingCount > 0 && (
            <div className="flex justify-center pt-1">
              <button
                type="button"
                onClick={() => setShowAllInCity(true)}
                className="rounded-xl border border-white/15 bg-cinema-surface px-5 py-2.5 text-xs font-bold text-cgv-gold transition hover:border-cgv-gold/50 hover:bg-cgv-gold/10"
              >
                Xem thêm {remainingCount} rạp tại {activeCity?.name}
              </button>
            </div>
          )}
        </>
      )}
    </div>
  );
}
