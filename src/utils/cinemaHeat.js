// ============================================================================
// TÍNH ĐỘ HOT CỤM RẠP ĐỘNG THEO SỐ LƯỢNG SUẤT CHIẾU (API-READY)
// Hỗ trợ 2 ngữ cảnh: 'all_movies' (tổng suất của rạp) & 'selected_movie' (theo phim đang chọn)
// ============================================================================

export const CINEMA_HEAT_CONFIG = {
  all_movies: {
    hotMinShowtimes: 18,
    busyMinShowtimes: 10,
    topPercentileHot: 0.25,
  },
  selected_movie: {
    hotMinShowtimes: 6,
    busyMinShowtimes: 3,
    topPercentileHot: 0.25,
  },
};

/**
 * Chuẩn hóa số lượng suất chiếu từ mảng hoặc số nguyên
 */
function resolveShowtimeCount(showtimesForCinema) {
  if (Array.isArray(showtimesForCinema)) {
    return showtimesForCinema.length;
  }
  const num = Number(showtimesForCinema);
  return Number.isFinite(num) && num > 0 ? Math.floor(num) : 0;
}

/**
 * Tính độ hot động của một cụm rạp theo số lượng suất chiếu và ngữ cảnh hiện tại
 */
export function computeCinemaHeat({
  cinema,
  showtimesForCinema,
  contextPoolCounts = [],
  context = 'all_movies',
  config = CINEMA_HEAT_CONFIG,
}) {
  const cfg = config[context] || config.all_movies;
  const count = resolveShowtimeCount(showtimesForCinema);

  // Fallback khi dữ liệu suất chiếu rỗng / chưa có API
  if (count <= 0) {
    if (cinema?.isHot) {
      return {
        level: 'hot',
        count: 0,
        label: 'Rạp Hot',
        countText: '',
        isFallback: true,
      };
    }
    return {
      level: 'none',
      count: 0,
      label: '',
      countText: '',
      isFallback: true,
    };
  }

  // So sánh tương đối trong tập rạp cùng ngữ cảnh (top 25% khi có >= 4 rạp & có chênh lệch)
  const validPool = (contextPoolCounts || [])
    .filter((n) => Number.isFinite(n) && n > 0)
    .sort((a, b) => a - b);

  let p75 = Infinity;
  let hasVariance = false;
  if (validPool.length >= 4) {
    const minVal = validPool[0];
    const maxVal = validPool[validPool.length - 1];
    hasVariance = maxVal > minVal;
    const pIdx = Math.min(
      validPool.length - 1,
      Math.floor((validPool.length - 1) * (1 - cfg.topPercentileHot))
    );
    p75 = validPool[pIdx];
  }

  let level = 'normal';
  if (context === 'selected_movie') {
    if (
      count >= cfg.hotMinShowtimes ||
      (hasVariance && count >= p75 && count >= cfg.busyMinShowtimes + 1)
    ) {
      level = 'hot';
    } else if (count >= cfg.busyMinShowtimes) {
      level = 'busy';
    }
  } else {
    if (
      count >= cfg.hotMinShowtimes ||
      (hasVariance && count >= p75 && count >= cfg.busyMinShowtimes + 4)
    ) {
      level = 'hot';
    } else if (count >= cfg.busyMinShowtimes) {
      level = 'busy';
    }
  }

  const label =
    level === 'hot' ? 'Rạp Hot' : level === 'busy' ? 'Nhiều suất' : '';
  const countText =
    context === 'selected_movie' ? `${count} suất phim này` : `${count} suất`;

  return {
    level,
    count,
    label,
    countText,
    isFallback: false,
  };
}
