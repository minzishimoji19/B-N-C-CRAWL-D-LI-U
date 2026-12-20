import {
  CINEMAS,
  CITIES,
  MOVIES,
  SHOWTIMES,
  getCinemasForMovie,
  getMoviesForCinema,
  getShowtimesForCinemaMovie,
  normalizeVietnamese,
} from '../data/cgvNationwideData.js';
import { getMockSeatLayout } from '../data/mockSeatLayouts.js';
import {
  normalizeCinemaId,
  normalizeRoomName,
  resolveRealSeatLayout,
} from '../config/cinemaFormats.js';

export { normalizeCinemaId };

// ============================================================================
// LỚP API SERVICE TẬP TRUNG (NỐI API THẬT TỪ BACKEND CGV3D + FALLBACK AN TOÀN)
// ============================================================================

export const USE_MOCK_API = false;
export const USE_REAL_ROOM_LAYOUTS = true;
export const HAS_REALTIME_SEAT_API = false;
// Delayed snapshots are opt-in so a missing backend/database never changes the
// existing seat-selection experience. Enable with VITE_ENABLE_SEAT_SNAPSHOT_SYNC=true.
export const USE_SEAT_SNAPSHOT_SYNC = import.meta.env?.VITE_ENABLE_SEAT_SNAPSHOT_SYNC === 'true';
export const SEAT_SNAPSHOT_MAX_AGE_MS =
  Math.max(1, Number(import.meta.env?.VITE_SEAT_SNAPSHOT_MAX_AGE_MINUTES || 15)) * 60_000;
export const API_BASE_URL = (import.meta.env?.VITE_API_BASE_URL || '/api/v1').replace(/\/$/, '');

/**
 * Danh sách các định dạng / phòng chiếu ĐẶC BIỆT bị loại bỏ khỏi luồng đặt vé 2D ưu đãi
 * (do không phải 2D hoặc không áp dụng được voucher đối tác CGV).
 * Bạn có thể thêm/bớt trực tiếp trong mảng này; mọi định dạng 2D còn lại sẽ được giữ và tự phân nhóm.
 */
export const EXCLUDED_SPECIAL_FORMATS = [
  // Mọi định dạng 3D (3D, IMAX 3D, 4DX 3D, SCREENX 3D, ULTRA 4DX-SCX3D...)
  '3D',
  // Các phòng / định dạng đặc biệt không áp dụng voucher đối tác CGV
  'IMAX',
  '4DX',
  'ULTRA 4DX',
  'SCREENX',
  'SCX',
  'GOLD CLASS',
  'GOLDCLASS',
  'STARIUM',
  "L'AMOUR",
  'LAMOUR',
  'CINE & FORET',
  'CINE FORET',
  'CINE & FOREST',
  'CINE FOREST',
  'CINE & LIVING ROOM',
  'CINE LIVING ROOM',
  'CINE LIVINGROOM',
  'PREMIUM',
  'TEMPUR',
  // NGOẠI LỆ DUY NHẤT: SWEETBOX được giữ lại (cả phòng Sweetbox lẫn ghế đôi Sweet Box)
  // --- Tùy chọn: bỏ comment nếu muốn loại thêm phòng/định dạng 2D đặc biệt ---
  // 'CINE SUITE',
  // 'ATMOS',
];

// Mã showing_type của CGV cho Suất chiếu sớm / Sneak Show / Suất đặc biệt
export const EXCLUDED_SHOWING_TYPES = ['99'];

// Bật/tắt lọc Suất chiếu Sớm (suất có show_date < release_date hoặc showing_type='99' / cờ sneakshow)
export const EXCLUDE_EARLY_SHOWTIMES = true;

// Danh sách 14 cụm rạp có "infinity-vision" trong specials[] của /api/v1/cinemas (tự đồng bộ lại khi fetchCinemas chạy)
export const INFINITY_VISION_CINEMA_IDS = [
  '001', // CGV Vincom Center Bà Triệu
  '004', // CGV Hùng Vương Plaza
  '019', // CGV Big C Đồng Nai
  '023', // CGV Vincom Thủ Đức
  '024', // CGV Vivo City
  '025', // CGV Vincom Đà Nẵng
  '026', // CGV Buôn Mê Thuột
  '027', // CGV Aeon Long Biên
  '033', // CGV Hoàng Văn Thụ
  '054', // CGV Vincom Royal City
  '057', // CGV Sư Vạn Hạnh
  '071', // CGV Vincom Center Landmark 81
  '090', // CGV Aeon Hà Đông
  '098', // CGV Aeon Mall Hải Phòng
];

// Bảng cấu hình phòng INFINITY VISION cố định theo từng rạp (Lớp a), kết hợp với logic tách cụm (Lớp b)
export const INFINITY_VISION_ROOMS_BY_CINEMA = {
  '019': ['Cinema 4'], // CGV Big C Đồng Nai
  '024': ['Cinema 4'], // CGV Vivo City
  '025': ['Cinema 4'], // CGV Vincom Đà Nẵng
  '026': ['Cinema 5'], // CGV Buôn Mê Thuột
  '027': ['Cinema 4', 'Cinema 6', 'Cinema 8'], // CGV Aeon Long Biên
  '057': ['Cinema 3'], // CGV Sư Vạn Hạnh
  '090': ['Cinema 4'], // CGV Aeon Hà Đông
  '098': ['Cinema 2'], // CGV Aeon Mall Hải Phòng
  // 6 rạp còn lại (001, 004, 023, 033, 054, 071) dùng chung logic dự phòng Lớp (b) theo thứ tự mảng items
};

const infinityVisionCinemaIdSet = new Set(INFINITY_VISION_CINEMA_IDS);
const movieReleaseDateMap = new Map();

const CACHE_TTL_MS = 120_000;
const showtimeCache = new Map();
const showtimeInFlight = new Map();
const latestSeatMapStore = new Map();

// ============================================================================
// THEO DÕI TRẠNG THÁI API REALTIME CHO UI & LOG CHẨN ĐOÁN
// ============================================================================

const statusListeners = new Set();

let apiStatus = {
  mode: USE_MOCK_API ? 'mock' : 'checking', // 'checking' | 'live' | 'partial_upstream_error' | 'upstream_error' | 'backend_offline' | 'mock'
  baseUrl: API_BASE_URL,
  lastStatusCode: null,
  lastFailureKind: null,
  lastErrorCode: null,
  lastError: null,
  lastUrl: null,
  lastCheckedAt: null,
  liveEndpoints: [],
  failedEndpoints: [],
  endpoints: {
    movies: { status: 'idle', statusCode: null, errorCode: null, error: null },
    cinemas: { status: 'idle', statusCode: null, errorCode: null, error: null },
    showtimes: { status: 'idle', statusCode: null, errorCode: null, error: null },
  },
};

export function classifyApiFailure({
  statusCode = null,
  errorCode = null,
  errorMessage = null,
  isNetworkError = false,
  isTimeout = false,
  timeoutMs = 12000,
} = {}) {
  const codeUpper = String(errorCode || '').toUpperCase();
  if (
    statusCode === 502 ||
    statusCode === 503 ||
    statusCode === 504 ||
    codeUpper.startsWith('UPSTREAM_')
  ) {
    return {
      failureKind: 'upstream_error',
      reason: `HTTP ${statusCode ?? 502} (${errorCode || 'CGVUpstreamError'}) — CGV upstream đang lỗi`,
    };
  }

  if (isTimeout) {
    return {
      failureKind: 'backend_offline',
      reason: `Timeout sau ${timeoutMs}ms (backend không phản hồi)`,
    };
  }

  if (isNetworkError || (statusCode === 500 && !errorCode)) {
    return {
      failureKind: 'backend_offline',
      reason: 'Backend chưa bật hoặc không phản hồi (127.0.0.1:8000)',
    };
  }

  return {
    failureKind: 'http_error',
    reason: `HTTP ${statusCode ?? 'ERR'}${errorCode ? ` (${errorCode})` : ''}${
      errorMessage ? `: ${errorMessage}` : ''
    }`,
  };
}

function deriveOverallMode(endpoints) {
  const entries = Object.values(endpoints || {});
  const hasLive = entries.some((e) => e.status === 'live');
  const hasUpstream = entries.some((e) => e.status === 'upstream_error');
  const hasOffline = entries.some((e) => e.status === 'backend_offline');
  const hasOtherErr = entries.some((e) => e.status === 'http_error');

  if (hasLive && (hasUpstream || hasOffline || hasOtherErr)) {
    return 'partial_upstream_error';
  }
  if (hasLive) return 'live';
  if (hasUpstream) return 'upstream_error';
  if (hasOffline) return 'backend_offline';
  if (hasOtherErr) return 'backend_offline';
  return 'checking';
}

function notifyStatusListeners() {
  const snapshot = getApiStatus();
  statusListeners.forEach((fn) => {
    try {
      fn(snapshot);
    } catch {
      // Bỏ qua lỗi listener
    }
  });
}

function updateEndpointStatus(
  endpointKey,
  { ok, failureKind = null, statusCode = null, errorCode = null, error = null, url = null }
) {
  const key = apiStatus.endpoints[endpointKey] ? endpointKey : 'showtimes';
  const nextStatus = ok ? 'live' : failureKind || 'backend_offline';
  const nextEndpoints = {
    ...apiStatus.endpoints,
    [key]: {
      status: nextStatus,
      statusCode,
      errorCode,
      error,
    },
  };

  const liveEndpoints = Object.entries(nextEndpoints)
    .filter(([, v]) => v.status === 'live')
    .map(([k]) => k);
  const failedEndpoints = Object.entries(nextEndpoints)
    .filter(([, v]) => v.status !== 'idle' && v.status !== 'live')
    .map(([k]) => k);

  apiStatus = {
    ...apiStatus,
    mode: deriveOverallMode(nextEndpoints),
    lastStatusCode: statusCode,
    lastFailureKind: ok ? null : failureKind,
    lastErrorCode: ok ? null : errorCode,
    lastError: error,
    lastUrl: url,
    lastCheckedAt: new Date().toISOString(),
    liveEndpoints,
    failedEndpoints,
    endpoints: nextEndpoints,
  };
  notifyStatusListeners();
}

export function getApiStatus() {
  return {
    ...apiStatus,
    liveEndpoints: [...apiStatus.liveEndpoints],
    failedEndpoints: [...apiStatus.failedEndpoints],
    endpoints: {
      movies: { ...apiStatus.endpoints.movies },
      cinemas: { ...apiStatus.endpoints.cinemas },
      showtimes: { ...apiStatus.endpoints.showtimes },
    },
  };
}

export function subscribeApiStatus(listener) {
  if (typeof listener !== 'function') return () => {};
  statusListeners.add(listener);
  listener(getApiStatus());
  return () => {
    statusListeners.delete(listener);
  };
}

export function clearApiCache() {
  showtimeCache.clear();
  showtimeInFlight.clear();
  latestSeatMapStore.clear();
}

export async function checkBackendHealth({ timeoutMs = 4000 } = {}) {
  const healthUrl = API_BASE_URL.endsWith('/api/v1')
    ? `${API_BASE_URL.slice(0, -7)}/health`
    : `${API_BASE_URL}/health`;

  const controller = typeof AbortController !== 'undefined' ? new AbortController() : null;
  const timer = controller ? setTimeout(() => controller.abort(), timeoutMs) : null;

  try {
    const res = await fetch(healthUrl, {
      headers: { Accept: 'application/json' },
      signal: controller?.signal,
    });
    if (!res.ok) {
      console.warn(`[cinemaApi] HEALTH FAIL GET ${healthUrl} -> status=${res.status}`);
      return { ok: false, statusCode: res.status, url: healthUrl };
    }
    const json = await res.json().catch(() => ({}));
    console.info(`[cinemaApi] HEALTH OK ${res.status} GET ${healthUrl}`, json);
    return { ok: true, statusCode: res.status, url: healthUrl, data: json };
  } catch (err) {
    const reason = err?.name === 'AbortError' ? `Timeout sau ${timeoutMs}ms` : err?.message || 'Lỗi kết nối';
    console.warn(`[cinemaApi] HEALTH ERR GET ${healthUrl} -> ${reason}`);
    return { ok: false, statusCode: null, url: healthUrl, error: reason };
  } finally {
    if (timer) clearTimeout(timer);
  }
}

// ============================================================================
// HELPERS CHUNG
// ============================================================================

function delay(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

function hashString(str) {
  let h = 2166136261;
  for (let i = 0; i < str.length; i++) {
    h ^= str.charCodeAt(i);
    h = Math.imul(h, 16777619);
  }
  return Math.abs(h);
}

function canonicalCinemaKey(name = '') {
  return normalizeVietnamese(name)
    .replace(/^cgv\s+/i, '')
    .replace(/\b(vincom|center|plaza|mega|mall|tttm)\b/g, ' ')
    .replace(/[^a-z0-9]+/g, ' ')
    .trim();
}

function matchMockCinema(apiCinema) {
  const apiNorm = normalizeVietnamese(apiCinema?.cinema_name || '');
  const apiCanon = canonicalCinemaKey(apiCinema?.cinema_name || '');
  if (!apiNorm) return null;

  return (
    CINEMAS.find((c) => normalizeVietnamese(c.name) === apiNorm) ||
    CINEMAS.find((c) => canonicalCinemaKey(c.name) === apiCanon) ||
    CINEMAS.find((c) => {
      const cCanon = canonicalCinemaKey(c.name);
      return cCanon && apiCanon && (cCanon.includes(apiCanon) || apiCanon.includes(cCanon));
    }) ||
    null
  );
}

function resolveCityInfo(rawCityName = '', matchedMock = null) {
  if (matchedMock) {
    return { cityId: matchedMock.cityId, cityName: matchedMock.cityName };
  }
  const cityNorm = normalizeVietnamese(rawCityName)
    .replace(/^(tp\.?\s*|thanh pho\s*|tinh\s*)/, '')
    .trim();

  const found = CITIES.find((c) => {
    const cNorm = normalizeVietnamese(c.name)
      .replace(/^(tp\.?\s*|thanh pho\s*|tinh\s*)/, '')
      .trim();
    return cNorm === cityNorm || cNorm.includes(cityNorm) || cityNorm.includes(cNorm);
  });

  if (found) {
    return { cityId: found.id, cityName: found.name };
  }
  return {
    cityId: 'other',
    cityName: rawCityName || 'Khác',
  };
}

function extractDistrictFromAddress(address = '') {
  const match = String(address).match(/(?:Quận|Q\.|Huyện|H\.|TP\.|Thị xã|TX\.)\s*([^,]+)/i);
  if (match && match[1]) {
    return match[1].trim();
  }
  return 'Trung tâm';
}

async function requestApiJson(path, { timeoutMs = 12000, endpointKey = 'showtimes' } = {}) {
  const fullUrl = `${API_BASE_URL}${path}`;
  const controller = typeof AbortController !== 'undefined' ? new AbortController() : null;
  const timer = controller ? setTimeout(() => controller.abort(), timeoutMs) : null;

  try {
    const res = await fetch(fullUrl, {
      headers: { Accept: 'application/json' },
      signal: controller?.signal,
    });

    if (!res.ok) {
      const errJson = await res.json().catch(() => null);
      const errorCode = errJson?.error?.code || null;
      const errorMessage = errJson?.error?.message || null;
      const { failureKind, reason } = classifyApiFailure({
        statusCode: res.status,
        errorCode,
        errorMessage,
        timeoutMs,
      });

      console.warn(
        `[cinemaApi] FALLBACK (${endpointKey} | ${failureKind}) GET ${fullUrl} -> status=${res.status} code=${errorCode || 'NONE'} | ${reason}`
      );
      updateEndpointStatus(endpointKey, {
        ok: false,
        failureKind,
        statusCode: res.status,
        errorCode,
        error: reason,
        url: fullUrl,
      });
      const err = new Error(reason);
      err.statusCode = res.status;
      err.failureKind = failureKind;
      err.errorCode = errorCode;
      throw err;
    }

    const json = await res.json();
    console.info(`[cinemaApi] OK ${res.status} GET ${fullUrl}`);
    updateEndpointStatus(endpointKey, {
      ok: true,
      statusCode: res.status,
      error: null,
      url: fullUrl,
    });
    return json?.data ?? json;
  } catch (err) {
    if (!err?.statusCode) {
      const isTimeout = err?.name === 'AbortError';
      const { failureKind, reason } = classifyApiFailure({
        isNetworkError: !isTimeout,
        isTimeout,
        timeoutMs,
      });
      console.warn(
        `[cinemaApi] FALLBACK (${endpointKey} | ${failureKind}) GET ${fullUrl} -> status=NETWORK | ${reason}`
      );
      updateEndpointStatus(endpointKey, {
        ok: false,
        failureKind,
        statusCode: null,
        errorCode: null,
        error: reason,
        url: fullUrl,
      });
    }
    throw err;
  } finally {
    if (timer) clearTimeout(timer);
  }
}

// ============================================================================
// BỘ LỌC CỨNG 2D, CHUẨN HÓA SUẤT CHIẾU & KHỚP TÊN PHIM / RẠP
// ============================================================================

function normalizeFormatMatchText(text = '') {
  return normalizeVietnamese(String(text || ''))
    .replace(/['’]/g, '')
    .replace(/[^a-z0-9]+/g, ' ')
    .replace(/\s+/g, ' ')
    .trim();
}

function escapeRegExp(str) {
  return str.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}

const EXCLUDED_FORMAT_MATCHERS = EXCLUDED_SPECIAL_FORMATS.map((label) => {
  const token = normalizeFormatMatchText(label);
  if (!token) return null;

  if (token === '3d') {
    return {
      label,
      regex: /(?:^|[^0-9])3d(?:\b|$)/i,
    };
  }

  const pattern = token.split(' ').map(escapeRegExp).join('\\s+');
  return {
    label,
    regex: new RegExp(`\\b${pattern}(?:2d|3d)?\\b`, 'i'),
  };
}).filter(Boolean);

const EARLY_SPECIAL_META_REGEX =
  /\b(sneak(?:\s*show)?|early(?:\s*show|\s*screening|\s*access)?|special(?:\s*show|\s*screening|\s*event)?|suat\s*chieu\s*som|chieu\s*som|suat\s*dac\s*biet|dac\s*biet)\b/i;

const EARLY_SPECIAL_TITLE_REGEX =
  /\b(sneak(?:\s*show)?|early\s*(?:show|screening|release|access)|special\s*(?:show|screening|event)|suat\s*chieu\s*som|chieu\s*som|suat\s*dac\s*biet)\b/i;

export function isEarlyOrSpecialShowtime(raw) {
  if (!raw) return false;

  if (
    raw.is_sneakshow ||
    raw.isSneakShow ||
    raw.sneak_show ||
    raw.is_early ||
    raw.is_special ||
    raw.is_special_show
  ) {
    return true;
  }

  const showingTypeCode = String(
    raw.showing_type ?? raw.show_type ?? raw.session_type ?? ''
  ).trim();
  if (showingTypeCode && EXCLUDED_SHOWING_TYPES.includes(showingTypeCode)) {
    return true;
  }

  const metaText = normalizeFormatMatchText(
    [
      raw.format_name,
      raw.showing_type,
      raw.show_type,
      raw.session_type,
      raw.note,
      raw.attributes,
      raw.room_name,
    ]
      .filter(Boolean)
      .join(' ')
  );
  if (metaText && EARLY_SPECIAL_META_REGEX.test(metaText)) {
    return true;
  }

  const titleText = normalizeFormatMatchText(
    [raw.movie_title, raw.title].filter(Boolean).join(' ')
  );
  if (titleText && EARLY_SPECIAL_TITLE_REGEX.test(titleText)) {
    return true;
  }

  return false;
}

function extractIsoDate(rawDate) {
  if (!rawDate) return null;
  const match = String(rawDate).trim().match(/^(\d{4}-\d{2}-\d{2})/);
  return match ? match[1] : null;
}

function resolveMovieReleaseDate(rawShowtime, explicitReleaseDate = null) {
  const direct = extractIsoDate(
    explicitReleaseDate ||
      rawShowtime?.release_date ||
      rawShowtime?.premiere_date ||
      rawShowtime?.releaseDate
  );
  if (direct) return direct;

  const keys = [
    rawShowtime?.movie_id != null ? `id:${String(rawShowtime.movie_id).trim()}` : null,
    rawShowtime?.movie_sku != null ? `sku:${String(rawShowtime.movie_sku).trim()}` : null,
    rawShowtime?.movieId != null ? `id:${String(rawShowtime.movieId).trim()}` : null,
    rawShowtime?.movieSku != null ? `sku:${String(rawShowtime.movieSku).trim()}` : null,
    rawShowtime?.movie_title
      ? `title:${normalizeVietnamese(rawShowtime.movie_title)}`
      : null,
  ].filter(Boolean);

  for (const k of keys) {
    if (movieReleaseDateMap.has(k)) {
      return movieReleaseDateMap.get(k);
    }
  }
  return null;
}

export function isBeforeMovieReleaseDate(rawShowtime, explicitReleaseDate = null) {
  const showDate = extractIsoDate(rawShowtime?.show_date || rawShowtime?.date);
  const releaseDate = resolveMovieReleaseDate(rawShowtime, explicitReleaseDate);
  return Boolean(showDate && releaseDate && showDate < releaseDate);
}

export function getExcludedFormatReason(raw, { releaseDate = null } = {}) {
  if (!raw) return 'INVALID';
  if (EXCLUDE_EARLY_SHOWTIMES) {
    if (isBeforeMovieReleaseDate(raw, releaseDate)) {
      return 'SUẤT CHIẾU SỚM (TRƯỚC NGÀY KHỞI CHIẾU)';
    }
    if (isEarlyOrSpecialShowtime(raw)) {
      return 'SUẤT CHIẾU SỚM / ĐẶC BIỆT';
    }
  }

  // Không đưa raw.theater vào kiểm tra vì theater thường chứa tên cụm rạp (VD: "CGV Indochina Plaza Ha Noi")
  const combined = normalizeFormatMatchText(
    [
      raw.format_name,
      raw.language_code,
      raw.room_name,
      raw.format,
      raw.screen_type,
      raw.version,
      raw.attributes,
    ]
      .filter(Boolean)
      .join(' ')
  );

  for (const matcher of EXCLUDED_FORMAT_MATCHERS) {
    if (matcher.regex.test(combined)) {
      return matcher.label;
    }
  }
  return null;
}

export function isStandard2DShowtime(raw, options = {}) {
  return Boolean(raw) && getExcludedFormatReason(raw, options) === null;
}

function parseStartTimeMinutes(startTime) {
  const m = String(startTime || '').trim().match(/^(\d{1,2}):(\d{2})/);
  if (!m) return null;
  return Number(m[1]) * 60 + Number(m[2]);
}

function isPlain2DForInfinitySplit(s) {
  const fmt = String(s?.format_name || '').trim();
  const lang = String(s?.language_code || '').trim();
  const room = String(s?.room_name || '').trim();
  if (!/^2d\b/i.test(fmt)) return false;
  if (fmt.includes('|')) return false;
  if (/3d/i.test(lang)) return false;
  if (/cine\s*&?\s*suite|sweet\s*box/i.test(room)) return false;
  return true;
}

/**
 * Tự động đánh dấu _isInfinityVision cho các suất 2D thuộc cụm INFINITY VISION:
 * - Chỉ chạy trên các rạp có "infinity-vision" trong specials[]
 * - Kết hợp 2 lớp: (a) bảng INFINITY_VISION_ROOMS_BY_CINEMA và (b) cụm tách thứ 2 trong thứ tự mảng items
 */
export function annotateInfinityVisionShowtimes(
  rawItems,
  { cinemaIdHint = null, ivCinemaSet = infinityVisionCinemaIdSet } = {}
) {
  if (!Array.isArray(rawItems) || rawItems.length === 0) return [];

  const result = rawItems.slice();
  const groups = new Map();

  rawItems.forEach((item, idx) => {
    const cid = normalizeCinemaId(item?.cinema_id || cinemaIdHint || '');
    const movieKey =
      item?.movie_id != null
        ? `id:${String(item.movie_id).trim()}`
        : item?.movie_sku != null
        ? `sku:${String(item.movie_sku).trim()}`
        : item?.movie_title
        ? `title:${normalizeVietnamese(item.movie_title)}`
        : 'SINGLE';
    const gKey = `${cid}__${movieKey}`;
    if (!groups.has(gKey)) groups.set(gKey, { cid, entries: [] });
    groups.get(gKey).entries.push({ idx, item });
  });

  for (const { cid, entries } of groups.values()) {
    if (!cid || !ivCinemaSet.has(cid)) continue;

    const staticRooms = new Set(
      (INFINITY_VISION_ROOMS_BY_CINEMA[cid] || []).map((r) => normalizeRoomName(r))
    );
    const perFormatState = new Map();

    for (const { idx, item } of entries) {
      if (!isPlain2DForInfinitySplit(item)) {
        for (const st of perFormatState.values()) {
          if (st.seenFirstBlock) st.separated = true;
        }
        continue;
      }

      const fmtKey = String(item.format_name || '').trim().toLowerCase();
      for (const [otherKey, st] of perFormatState.entries()) {
        if (otherKey !== fmtKey && st.seenFirstBlock) {
          st.separated = true;
        }
      }

      if (!perFormatState.has(fmtKey)) {
        perFormatState.set(fmtKey, {
          seenFirstBlock: false,
          separated: false,
          lastStartMinutes: null,
        });
      }
      const state = perFormatState.get(fmtKey);
      const startMinutes = parseStartTimeMinutes(item.start_time || item.startTime);

      if (
        state.seenFirstBlock &&
        state.lastStartMinutes != null &&
        startMinutes != null &&
        state.lastStartMinutes - startMinutes >= 60
      ) {
        state.separated = true;
      }

      const roomMatch = staticRooms.has(normalizeRoomName(item.room_name));
      if (roomMatch || state.separated) {
        result[idx] = { ...item, _isInfinityVision: true };
      }

      state.seenFirstBlock = true;
      if (startMinutes != null) {
        state.lastStartMinutes = startMinutes;
      }
    }
  }

  return result;
}

export function extractRoomVariant(raw) {
  const formatName = String(raw?.format_name || '').trim();
  const langCode = String(raw?.language_code || '').trim();
  const roomName = String(raw?.room_name || '').trim();
  const screenType = String(raw?.screen_type || '').trim();
  const combined = `${formatName} ${langCode} ${roomName} ${screenType}`;

  if (/sweet\s*box/i.test(combined)) {
    return 'Sweetbox';
  }
  if (raw?._isInfinityVision || /infinity(?:\s*vision)?/i.test(combined)) {
    return 'INFINITY VISION';
  }
  if (/cine\s*&?\s*suite/i.test(combined)) {
    return 'Cine Suite';
  }
  if (/atmos/i.test(combined)) {
    return 'ATMOS';
  }
  if (/\blaser\b/i.test(combined)) {
    return 'Laser';
  }

  if (formatName.includes('|')) {
    const suffix = formatName
      .split('|')
      .slice(1)
      .join(' ')
      .replace(/\bcinema\b/gi, '')
      .trim();
    if (suffix) {
      return suffix
        .toLowerCase()
        .replace(/\b[a-z]/g, (ch) => ch.toUpperCase());
    }
  }

  return null;
}

export function normalizeFormatLabel(raw) {
  const variant = extractRoomVariant(raw);
  if (variant) {
    return /^2d\b/i.test(variant) ? variant : `2D ${variant}`;
  }

  const langCode = String(raw?.language_code || '').trim();
  if (langCode && /^2d\s+.+/i.test(langCode)) {
    return langCode;
  }

  return '2D';
}

export function normalizeLanguageType(raw) {
  const combined = normalizeVietnamese(
    [
      raw?.format_name,
      raw?.subtitle,
      raw?.language,
      raw?.version,
      raw?.showing_type,
      raw?.languageType,
    ]
      .filter(Boolean)
      .join(' ')
  );

  const hasEngSub = /\b(english\s*sub|eng\s*sub|en\s*sub|phu\s*de\s*anh)\b/.test(combined);
  const hasVoiceOver =
    /\b(thuyet\s*minh|voice\s*over|tm)\b/.test(combined) || combined.includes('thuyet minh');
  const hasVietDub =
    /\b(vietnam(?:ese)?\s*dub|long\s*tieng|dub|lt)\b/.test(combined) ||
    combined.includes('long tieng');
  const hasBilingualSub =
    /\b(eng\s*&\s*viet|viet\s*&\s*eng|english\s*&\s*vietnam|song\s*ngu)\b/.test(combined);
  const hasVietSub = /\b(vietnam(?:ese)?\s*sub|viet\s*sub|vn\s*sub|phu\s*de\s*viet)\b/.test(
    combined
  );

  if (hasEngSub && hasVietDub) {
    return 'Lồng tiếng • Phụ đề Anh';
  }
  if (hasVoiceOver) {
    return 'Thuyết minh';
  }
  if (hasVietDub) {
    return 'Lồng tiếng';
  }
  if (hasBilingualSub) {
    return 'Phụ đề Việt & Anh';
  }
  if (hasEngSub) {
    return 'Phụ đề Anh';
  }
  if (hasVietSub) {
    return 'Phụ đề Việt';
  }
  return 'Phụ đề Việt';
}

export function normalizeShowtimeItem(s, fallbackDate = '') {
  const startTime = String(s.start_time || s.startTime || '').slice(0, 5);
  const hour = Number(startTime.split(':')[0]);
  const isEvening = Number.isFinite(hour) && hour >= 17;

  const originalBasePrice = isEvening ? 115000 : 95000;
  const kteaBasePrice = isEvening ? 85000 : 69000;

  const hasRealtime = HAS_REALTIME_SEAT_API && s.remaining_seats != null;
  const roomVariant = extractRoomVariant(s);
  const formatLabel = normalizeFormatLabel(s);
  const languageType = normalizeLanguageType(s);

  return {
    id: String(s.session_id || s.id),
    movieId: s.movie_id != null ? String(s.movie_id) : s.movieId ? String(s.movieId) : null,
    movieSku: s.movie_sku != null ? String(s.movie_sku) : s.movieSku ? String(s.movieSku) : null,
    movieTitle: s.movie_title || s.movieTitle || null,
    cinemaId: normalizeCinemaId(s.cinema_id || s.cinemaId || ''),
    cinemaName: s.cinema_name || s.cinemaName || null,
    date: s.show_date || s.date || fallbackDate,
    startTime,
    roomName: s.room_name || s.theater || s.roomName || 'Cinema 2D',
    roomVariant,
    format: '2D',
    formatLabel,
    rawFormatName: s.format_name || '',
    languageType,
    groupKey: `${roomVariant || 'STANDARD_2D'}__${languageType}`,
    groupTitle: `2D ${languageType}`,
    groupBadge: roomVariant || null,
    isSneakShow: Boolean(
      s.is_sneakshow ||
        s.isSneakShow ||
        /sneak|som|sớm/i.test(`${s.showing_type || ''} ${s.format_name || ''}`)
    ),
    availableSeats: hasRealtime ? Number(s.remaining_seats) : null,
    totalSeats: hasRealtime ? 80 : null,
    originalBasePrice,
    kteaBasePrice,
  };
}

export function matchMovieInShowtime(showtime, { movieId, movieSku, movieTitle } = {}) {
  if (!showtime) return false;
  if (movieId && showtime.movieId && String(showtime.movieId) === String(movieId)) {
    return true;
  }
  if (movieSku && showtime.movieSku && String(showtime.movieSku) === String(movieSku)) {
    return true;
  }
  if (movieSku && showtime.movieId && String(showtime.movieId) === String(movieSku)) {
    return true;
  }
  if (movieTitle && showtime.movieTitle) {
    return normalizeVietnamese(showtime.movieTitle) === normalizeVietnamese(movieTitle);
  }
  return false;
}

export function matchCinemaInShowtime(showtime, { cinemaId, cinemaName } = {}) {
  if (!showtime) return false;
  const targetCid = normalizeCinemaId(cinemaId);
  const showtimeCid = normalizeCinemaId(showtime.cinemaId);
  if (targetCid && showtimeCid && showtimeCid === targetCid) {
    return true;
  }
  if (cinemaName && showtime.cinemaName) {
    const a = canonicalCinemaKey(showtime.cinemaName);
    const b = canonicalCinemaKey(cinemaName);
    if (a && b && (a === b || a.includes(b) || b.includes(a))) {
      return true;
    }
  }
  return false;
}

// ============================================================================
// 1. FETCH MOVIES (GET /api/v1/movies)
// ============================================================================

function normalizePosterUrl(raw) {
  let url = String(raw || '').trim();
  if (!url) return '';
  if (url.startsWith('//')) {
    url = `https:${url}`;
  } else if (url.startsWith('/') && !url.startsWith('/posters/')) {
    url = `https://static-cgv.vncdn.vn${url}`;
  } else if (url.startsWith('http://static-cgv.vncdn.vn')) {
    url = url.replace(/^http:\/\//, 'https://');
  } else if (url.startsWith('http://www.cgv.vn')) {
    url = url.replace(/^http:\/\//, 'https://');
  }
  return /\s/.test(url) ? encodeURI(url) : url;
}

function normalizeTrailerUrl(rawMovie) {
  const candidates = [
    rawMovie?.trailer,
    rawMovie?.movie_trailer,
    rawMovie?.trailer_url,
    rawMovie?.trailerUrl,
    rawMovie?.youtube_url,
  ];
  for (const field of candidates) {
    let url = String(field || '').trim();
    if (!url) continue;
    if (url.startsWith('//')) {
      url = `https:${url}`;
    }
    return url;
  }
  return '';
}

function resolveMoviePosterCandidates(rawMovie) {
  const rawFields = [
    rawMovie?.thumbnail,
    rawMovie?.poster,
    rawMovie?.poster_url,
    rawMovie?.image,
    rawMovie?.image_url,
  ];
  const candidates = [];
  const seen = new Set();
  const addCandidate = (u) => {
    if (u && !seen.has(u)) {
      seen.add(u);
      candidates.push(u);
    }
  };

  for (const field of rawFields) {
    const url = normalizePosterUrl(field);
    if (!url) continue;

    let mirrorUrl = '';
    try {
      const parsed = new URL(url);
      if (parsed.hostname === 'static-cgv.vncdn.vn') {
        mirrorUrl = `https://www.cgv.vn${parsed.pathname}${parsed.search}`;
      }
      if (
        import.meta.env?.DEV &&
        (parsed.hostname === 'static-cgv.vncdn.vn' || parsed.hostname === 'www.cgv.vn')
      ) {
        addCandidate(`/__img_proxy?url=${encodeURIComponent(url)}`);
      }
    } catch {
      // Relative or non-standard URL -> keep direct
    }

    if (import.meta.env?.DEV) {
      addCandidate(mirrorUrl);
      addCandidate(url);
    } else {
      addCandidate(url);
      addCandidate(mirrorUrl);
    }
  }

  return candidates;
}

function localizeMovieCategory(rawCategory) {
  const val = String(rawCategory || '').trim();
  if (!val) return 'Đang chiếu';
  if (/^now\s*showing$/i.test(val)) return 'Đang chiếu';
  if (/^coming\s*soon$/i.test(val)) return 'Sắp chiếu';
  return val;
}

export async function fetchMovies() {
  if (!USE_MOCK_API) {
    try {
      const data = await requestApiJson('/movies', { endpointKey: 'movies' });
      const items = Array.isArray(data?.items) ? data.items : [];
      if (items.length > 0) {
        movieReleaseDateMap.clear();
        return items.map((m, idx) => {
          const fallbackPoster = `/posters/movie-${(idx % 8) + 1}.svg`;
          const posterCandidates = resolveMoviePosterCandidates(m);
          const resolvedPoster = posterCandidates[0] || '';
          const releaseDate = extractIsoDate(m.release_date || m.premiere_date || m.showing_date);
          if (releaseDate) {
            if (m.movie_id != null) movieReleaseDateMap.set(`id:${String(m.movie_id).trim()}`, releaseDate);
            if (m.sku != null) movieReleaseDateMap.set(`sku:${String(m.sku).trim()}`, releaseDate);
            if (m.title) movieReleaseDateMap.set(`title:${normalizeVietnamese(m.title)}`, releaseDate);
          }
          return {
            id: String(m.movie_id || m.sku),
            sku: String(m.sku || m.movie_id),
            title: m.title,
            genre: localizeMovieCategory(m.category),
            duration: m.duration_minutes ? `${m.duration_minutes} phút` : '120 phút',
            ageRating: m.rating_code || 'P',
            releaseDate,
            poster: resolvedPoster || fallbackPoster,
            posterCandidates,
            thumbnail: resolvedPoster || '',
            fallbackPoster,
            trailerUrl: normalizeTrailerUrl(m),
            isHot: Boolean(m.is_new || m.is_sneakshow || idx < 3),
            isSneakShow: Boolean(m.is_sneakshow),
            format: '2D',
            _source: 'live',
          };
        });
      }
      console.warn('[cinemaApi] GET /movies trả về 0 phim -> fallback sang dữ liệu mẫu');
      updateEndpointStatus('movies', {
        ok: false,
        statusCode: 200,
        error: 'API trả về danh sách phim rỗng',
        url: `${API_BASE_URL}/movies`,
      });
    } catch {
      // Đã log & cập nhật trạng thái trong requestApiJson
    }
  }

  return MOVIES.map((m) => ({
    ...m,
    sku: m.id,
    posterCandidates: m.poster ? [m.poster] : [],
    fallbackPoster: m.poster,
    trailerUrl: normalizeTrailerUrl(m),
    isSneakShow: Boolean(m.isSneakShow || m.id === 'avengers-ngay-tan-the'),
    _source: 'mock',
  }));
}

// ============================================================================
// 2. FETCH CINEMAS (GET /api/v1/cinemas + Merge 85 cụm rạp CGV)
// ============================================================================

function extractEligibleSpecialTags(specials = []) {
  if (!Array.isArray(specials)) return [];
  const tags = [];
  for (const sp of specials) {
    const raw = `${sp?.code || ''} ${sp?.title || ''}`.trim();
    if (!raw) continue;
    if (
      /gold\s*-?\s*class|lamour|l'amour|4dx|imax|screenx|starium|cine\s*-?\s*&?\s*fore(?:s)?t|cine\s*-?\s*&?\s*living|premium|arthouse/i.test(
        raw
      )
    ) {
      continue;
    }
    if (/infinity/i.test(raw)) tags.push('INFINITY VISION');
    else if (/cine\s*[-&]?\s*suite/i.test(raw)) tags.push('Cine Suite');
    else if (/sweet\s*box/i.test(raw)) tags.push('Sweetbox');
    else if (/atmos/i.test(raw)) tags.push('2D ATMOS');
  }
  return sortFormatTags(new Set(tags));
}

export async function fetchCinemas() {
  if (!USE_MOCK_API) {
    try {
      const data = await requestApiJson('/cinemas', { endpointKey: 'cinemas' });
      const items = Array.isArray(data?.items) ? data.items : [];
      if (items.length > 0) {
        const liveIvIds = new Set();
        const mapped = items.map((c) => {
          const matched = matchMockCinema(c);
          const { cityId, cityName } = resolveCityInfo(c.city, matched);
          const resolvedAddress =
            (c.address && c.address.trim()) || matched?.address || `${cityName}`;
          const resolvedDistrict = matched?.district || extractDistrictFromAddress(resolvedAddress);
          const cid = normalizeCinemaId(c.cinema_id);
          const specialFormatTags = extractEligibleSpecialTags(c.specials);
          const hasInfinityVision = specialFormatTags.includes('INFINITY VISION');
          if (hasInfinityVision) {
            liveIvIds.add(cid);
          }

          return {
            id: cid,
            cinemaCode: c.cinema_code || matched?.id || cid,
            name: c.cinema_name || matched?.name || 'CGV Cinema',
            cityId,
            cityName,
            district: resolvedDistrict,
            address: resolvedAddress,
            isHot: Boolean(matched?.isHot),
            hasInfinityVision,
            specialFormatTags,
            baseFormatTags: sortFormatTags(new Set(['2D', ...specialFormatTags])),
            formatLabel: '2D Ưu đãi',
            _source: 'live',
          };
        });
        if (liveIvIds.size > 0) {
          infinityVisionCinemaIdSet.clear();
          liveIvIds.forEach((id) => infinityVisionCinemaIdSet.add(id));
        }
        return mapped;
      }
      console.warn('[cinemaApi] GET /cinemas trả về 0 rạp -> fallback sang dữ liệu mẫu');
      updateEndpointStatus('cinemas', {
        ok: false,
        statusCode: 200,
        error: 'API trả về danh sách rạp rỗng',
        url: `${API_BASE_URL}/cinemas`,
      });
    } catch {
      // Đã log & cập nhật trạng thái trong requestApiJson
    }
  }

  return CINEMAS.map((c) => ({
    ...c,
    _source: 'mock',
  }));
}

// ============================================================================
// 3. FETCH SHOWTIMES (by-movie / by-cinema + lọc cứng 2D)
// ============================================================================

const TIME_SLOTS_POOL = [
  '09:15',
  '10:30',
  '11:45',
  '13:10',
  '14:25',
  '15:40',
  '17:05',
  '18:30',
  '19:45',
  '20:50',
  '22:00',
  '23:10',
];

function buildMockShowtimes({ movieId, cinemaId, date }) {
  if (!movieId || !cinemaId || !date) return [];
  const entry = getShowtimesForCinemaMovie(cinemaId, movieId);
  const movie = MOVIES.find((m) => m.id === movieId);
  const seedBase = hashString(`${movieId}_${cinemaId}_${date}`);

  const baseTimes = entry?.times?.length
    ? entry.times
    : ['10:30', '13:30', '16:15', '19:00', '21:15'];
  const mergedTimes = Array.from(
    new Set([
      ...baseTimes,
      TIME_SLOTS_POOL[seedBase % TIME_SLOTS_POOL.length],
      TIME_SLOTS_POOL[(seedBase + 3) % TIME_SLOTS_POOL.length],
      TIME_SLOTS_POOL[(seedBase + 7) % TIME_SLOTS_POOL.length],
    ])
  ).sort();

  const totalSeats = 80;
  const hasDubbed = movie?.ageRating === 'P' || movie?.ageRating === 'K' || seedBase % 3 === 0;

  return mergedTimes.map((startTime, idx) => {
    const slotSeed = hashString(`${movieId}_${cinemaId}_${date}_${startTime}`);
    const isEvening = Number(startTime.split(':')[0]) >= 17;

    let availableSeats = null;
    if (HAS_REALTIME_SEAT_API) {
      if (slotSeed % 17 === 0) {
        availableSeats = 0;
      } else if (slotSeed % 5 === 0) {
        availableSeats = 4 + (slotSeed % 10);
      } else {
        availableSeats = 26 + (slotSeed % 44);
      }
    }

    const languageType = hasDubbed && idx % 3 === 1 ? 'Lồng tiếng' : 'Phụ đề Việt';

    return {
      id: `${cinemaId}_${movieId}_${date}_${startTime.replace(':', '')}`,
      movieId,
      movieSku: movieId,
      cinemaId,
      date,
      startTime,
      roomName: `Cinema ${(slotSeed % 6) + 1}`,
      roomVariant: null,
      format: '2D',
      formatLabel: '2D',
      languageType,
      groupKey: `STANDARD_2D__${languageType}`,
      groupTitle: `2D ${languageType}`,
      groupBadge: null,
      isSneakShow: false,
      availableSeats,
      totalSeats: HAS_REALTIME_SEAT_API ? totalSeats : null,
      originalBasePrice: isEvening ? 115000 : 95000,
      kteaBasePrice: isEvening ? 85000 : 69000,
      _source: 'mock',
    };
  });
}

function buildExcludedRecord(s, reason) {
  return {
    movieId: s.movie_id != null ? String(s.movie_id) : s.movieId ? String(s.movieId) : null,
    movieSku: s.movie_sku != null ? String(s.movie_sku) : s.movieSku ? String(s.movieSku) : null,
    movieTitle: s.movie_title || s.movieTitle || null,
    cinemaId: normalizeCinemaId(s.cinema_id || s.cinemaId || ''),
    cinemaName: s.cinema_name || s.cinemaName || null,
    formatName: String(s.format_name || '').trim(),
    roomName: String(s.room_name || s.theater || '').trim(),
    reason,
  };
}

async function fetchLiveShowtimesByMovie(movieSkuOrId, date) {
  const cacheKey = `movie:${movieSkuOrId}_${date}`;
  const cached = showtimeCache.get(cacheKey);
  if (cached && Date.now() - cached.ts < CACHE_TTL_MS) {
    return { ok: true, items: cached.items, excludedItems: cached.excludedItems || [] };
  }

  const existingPromise = showtimeInFlight.get(cacheKey);
  if (existingPromise) {
    return existingPromise;
  }

  const requestPromise = (async () => {
    try {
      const data = await requestApiJson(
        `/showtimes/by-movie/${encodeURIComponent(movieSkuOrId)}?date=${encodeURIComponent(date)}`,
        { endpointKey: 'showtimes' }
      );
      const rawItems = Array.isArray(data?.items) ? data.items : [];
      const annotated = annotateInfinityVisionShowtimes(rawItems);
      const normalized = [];
      const excludedItems = [];
      for (const s of annotated) {
        const reason = getExcludedFormatReason(s);
        if (reason === null) {
          normalized.push({ ...normalizeShowtimeItem(s, date), _source: 'live' });
        } else {
          excludedItems.push(buildExcludedRecord(s, reason));
        }
      }
      normalized.sort((a, b) => a.startTime.localeCompare(b.startTime));

      showtimeCache.set(cacheKey, { ts: Date.now(), items: normalized, excludedItems });
      return { ok: true, items: normalized, excludedItems };
    } catch (err) {
      if (import.meta.env?.DEV) {
        console.warn(`[cinemaApi] Lỗi fetchLiveShowtimesByMovie(${movieSkuOrId}, ${date}):`, err);
      }
      return { ok: false, error: err, excludedItems: [] };
    } finally {
      showtimeInFlight.delete(cacheKey);
    }
  })();

  showtimeInFlight.set(cacheKey, requestPromise);
  return requestPromise;
}

async function fetchLiveShowtimesByCinema(cinemaId, date) {
  const normalizedCid = normalizeCinemaId(cinemaId);
  const cacheKey = `${normalizedCid}_${date}`;
  const cached = showtimeCache.get(cacheKey);
  if (cached && Date.now() - cached.ts < CACHE_TTL_MS) {
    return { ok: true, items: cached.items, excludedItems: cached.excludedItems || [] };
  }

  const existingPromise = showtimeInFlight.get(cacheKey);
  if (existingPromise) {
    return existingPromise;
  }

  const requestPromise = (async () => {
    try {
      const data = await requestApiJson(
        `/showtimes/by-cinema/${encodeURIComponent(normalizedCid)}?date=${encodeURIComponent(date)}`,
        { endpointKey: 'showtimes' }
      );
      const rawItems = Array.isArray(data?.items) ? data.items : [];
      const annotated = annotateInfinityVisionShowtimes(rawItems, { cinemaIdHint: normalizedCid });
      const normalized = [];
      const excludedItems = [];
      for (const s of annotated) {
        const reason = getExcludedFormatReason(s);
        if (reason === null) {
          normalized.push({ ...normalizeShowtimeItem(s, date), _source: 'live' });
        } else {
          excludedItems.push(buildExcludedRecord({ ...s, cinema_id: s.cinema_id || normalizedCid }, reason));
        }
      }
      normalized.sort((a, b) => a.startTime.localeCompare(b.startTime));

      showtimeCache.set(cacheKey, { ts: Date.now(), items: normalized, excludedItems });
      return { ok: true, items: normalized, excludedItems };
    } catch (err) {
      if (import.meta.env?.DEV) {
        console.warn(`[cinemaApi] Lỗi fetchLiveShowtimesByCinema(${normalizedCid}, ${date}):`, err);
      }
      return { ok: false, error: err, excludedItems: [] };
    } finally {
      showtimeInFlight.delete(cacheKey);
    }
  })();

  showtimeInFlight.set(cacheKey, requestPromise);
  return requestPromise;
}

export async function fetchShowtimesByMovie(movieSkuOrId, date) {
  if (!movieSkuOrId || !date) return [];

  if (!USE_MOCK_API) {
    const live = await fetchLiveShowtimesByMovie(movieSkuOrId, date);
    if (live.ok) {
      return live.items;
    }
  }

  // Fallback mock theo phim (KHÔNG ghi vào showtimeCache)
  const cinemas = getCinemasForMovie(movieSkuOrId);
  return cinemas.flatMap((c) =>
    buildMockShowtimes({ movieId: movieSkuOrId, cinemaId: c.id, date })
  );
}

export async function fetchShowtimesByCinema(cinemaId, date) {
  if (!cinemaId || !date) return [];

  if (!USE_MOCK_API) {
    const live = await fetchLiveShowtimesByCinema(cinemaId, date);
    if (live.ok) {
      return live.items;
    }
  }

  // Fallback mock theo rạp (KHÔNG ghi vào showtimeCache)
  const movies = getMoviesForCinema(cinemaId);
  return movies.flatMap((m) =>
    buildMockShowtimes({ movieId: m.id, cinemaId, date })
  );
}

export async function fetchShowtimes({
  movieId,
  movieSku,
  movieTitle,
  cinemaId,
  cinemaName,
  date,
}) {
  if (!movieId || !cinemaId || !date) return [];

  if (!USE_MOCK_API) {
    const byCinemaLive = await fetchLiveShowtimesByCinema(cinemaId, date);
    if (byCinemaLive.ok) {
      const matched = byCinemaLive.items.filter((s) =>
        matchMovieInShowtime(s, { movieId, movieSku, movieTitle })
      );
      if (matched.length > 0) {
        return matched;
      }
    }

    const byMovieLive = await fetchLiveShowtimesByMovie(movieSku || movieId, date);
    if (byMovieLive.ok) {
      // Nếu API thật đã trả về thành công, trả về đúng kết quả lọc thật (kể cả rỗng []), tuyệt đối không ghi đè mock
      return byMovieLive.items.filter((s) =>
        matchCinemaInShowtime(s, { cinemaId, cinemaName })
      );
    }

    if (byCinemaLive.ok) {
      return [];
    }
  }

  await delay(100);
  return buildMockShowtimes({ movieId, cinemaId, date }).filter((s) => s.format === '2D');
}

function formatLocalDateKey(dateObj) {
  const y = dateObj.getFullYear();
  const m = String(dateObj.getMonth() + 1).padStart(2, '0');
  const d = String(dateObj.getDate()).padStart(2, '0');
  return `${y}-${m}-${d}`;
}

function buildDefaultDateKeys(count = 7) {
  const now = new Date();
  const base = new Date(now.getFullYear(), now.getMonth(), now.getDate());
  const list = [];
  for (let i = 0; i < count; i++) {
    const d = new Date(base.getFullYear(), base.getMonth(), base.getDate() + i);
    list.push({ id: formatLocalDateKey(d), count: null });
  }
  return list;
}

export async function fetchAvailableShowtimeDates({
  movieId,
  movieSku,
  movieTitle,
  cinemaId,
  cinemaName,
  maxDays = 21,
} = {}) {
  const normalizedCid = normalizeCinemaId(cinemaId);
  if (!movieId || !normalizedCid) {
    return { dates: buildDefaultDateKeys(7), isLive: false, excludedFormats: [] };
  }

  if (USE_MOCK_API) {
    return { dates: buildDefaultDateKeys(7), isLive: false, excludedFormats: [] };
  }

  const now = new Date();
  const base = new Date(now.getFullYear(), now.getMonth(), now.getDate());

  const releaseDate = resolveMovieReleaseDate({
    movie_id: movieId,
    movie_sku: movieSku,
    movie_title: movieTitle,
  });

  let daysUntilRelease = 0;
  if (releaseDate) {
    const [ry, rm, rd] = releaseDate.split('-').map(Number);
    const relObj = new Date(ry, (rm || 1) - 1, rd || 1);
    daysUntilRelease = Math.max(0, Math.ceil((relObj.getTime() - base.getTime()) / 86400000));
  }

  const horizon = Math.min(30, Math.max(maxDays, daysUntilRelease + 7));

  const probeDate = async (dateKey) => {
    const byCinemaLive = await fetchLiveShowtimesByCinema(normalizedCid, dateKey);
    if (byCinemaLive.ok) {
      const matched = byCinemaLive.items.filter((s) =>
        matchMovieInShowtime(s, { movieId, movieSku, movieTitle })
      );
      const matchedExcluded = (byCinemaLive.excludedItems || []).filter((s) =>
        matchMovieInShowtime(s, { movieId, movieSku, movieTitle })
      );
      return { id: dateKey, ok: true, count: matched.length, excluded: matchedExcluded };
    }

    const byMovieLive = await fetchLiveShowtimesByMovie(movieSku || movieId, dateKey);
    if (byMovieLive.ok) {
      const matched = byMovieLive.items.filter((s) =>
        matchCinemaInShowtime(s, { cinemaId: normalizedCid, cinemaName })
      );
      const matchedExcluded = (byMovieLive.excludedItems || []).filter((s) =>
        matchCinemaInShowtime(s, { cinemaId: normalizedCid, cinemaName })
      );
      return { id: dateKey, ok: true, count: matched.length, excluded: matchedExcluded };
    }

    return { id: dateKey, ok: false, count: 0, excluded: [] };
  };

  const runBatch = async (offsets, concurrency = 5) => {
    const out = new Array(offsets.length);
    let idx = 0;
    const worker = async () => {
      while (true) {
        const cur = idx++;
        if (cur >= offsets.length) return;
        const d = new Date(base.getFullYear(), base.getMonth(), base.getDate() + offsets[cur]);
        out[cur] = await probeDate(formatLocalDateKey(d));
      }
    };
    await Promise.all(
      Array.from({ length: Math.min(concurrency, offsets.length) }, () => worker())
    );
    return out;
  };

  // Batch 1: 14 ngày đầu (0..13)
  const batch1End = Math.min(14, horizon);
  const batch1Offsets = Array.from({ length: batch1End }, (_, i) => i);
  const batch1Results = await runBatch(batch1Offsets, 5);

  const hasTailShowtimes = batch1Results.slice(10).some((r) => r.count > 0);
  const hasAnyBatch1 = batch1Results.some((r) => r.count > 0);
  const releaseAfterBatch1 = daysUntilRelease >= 13;

  let allResults = batch1Results;
  if (horizon > batch1End && (hasTailShowtimes || releaseAfterBatch1 || !hasAnyBatch1)) {
    const batch2Offsets = Array.from(
      { length: horizon - batch1End },
      (_, i) => batch1End + i
    );
    const batch2Results = await runBatch(batch2Offsets, 5);
    allResults = [...batch1Results, ...batch2Results];
  }

  const anyOk = allResults.some((r) => r.ok);
  if (!anyOk) {
    return { dates: buildDefaultDateKeys(7), isLive: false, excludedFormats: [] };
  }

  const available = allResults
    .filter((r) => r.count > 0)
    .map((r) => ({ id: r.id, count: r.count }));

  const totalKept = allResults.reduce((sum, r) => sum + (r.count || 0), 0);
  const allExcluded = allResults.flatMap((r) => r.excluded || []);
  const totalRawMatched = totalKept + allExcluded.length;

  const excludedFormats = Array.from(
    new Set(
      allExcluded.map((e) => {
        if (e.reason === 'SUẤT CHIẾU SỚM / ĐẶC BIỆT' || e.reason === 'SUẤT CHIẾU SỚM (TRƯỚC NGÀY KHỞI CHIẾU)') {
          return 'Suất chiếu sớm';
        }
        return e.formatName ? e.formatName.split('|')[0].trim() : e.roomName || e.reason;
      }).filter(Boolean)
    )
  );

  if (import.meta.env?.DEV) {
    const excludedDesc =
      totalKept === 0 && allExcluded.length > 0
        ? ` | Loại: ${Array.from(
            new Set(allExcluded.map((e) => `${e.formatName || '(empty)'} / ${e.roomName || '(empty)'} [${e.reason}]`))
          ).join('; ')}`
        : '';
    console.info(
      `[cinemaApi] Showtimes (${movieTitle || movieSku || movieId} @ ${cinemaName || normalizedCid}): raw=${totalRawMatched}, kept2D=${totalKept}${excludedDesc}`
    );
  }

  return { dates: available, isLive: true, totalRawMatched, excludedFormats };
}

const FORMAT_TAG_LANGUAGE_ORDER = [
  '2D Phụ đề Việt',
  '2D Phụ đề Anh',
  '2D Lồng tiếng',
  '2D Thuyết minh',
  '2D Phụ đề Việt & Anh',
  '2D Lồng tiếng • Phụ đề Anh',
];

export function sortFormatTags(tagSetOrList) {
  const arr = Array.from(tagSetOrList || []).filter(Boolean);
  return arr.sort((a, b) => {
    const aIsLang = a.startsWith('2D ');
    const bIsLang = b.startsWith('2D ');
    if (aIsLang !== bIsLang) return aIsLang ? -1 : 1;
    if (aIsLang && bIsLang) {
      const ia = FORMAT_TAG_LANGUAGE_ORDER.indexOf(a);
      const ib = FORMAT_TAG_LANGUAGE_ORDER.indexOf(b);
      if (ia !== -1 && ib !== -1) return ia - ib;
      if (ia !== -1) return -1;
      if (ib !== -1) return 1;
    }
    return a.localeCompare(b);
  });
}

export function extractFormatTagsFromShowtimes(items = []) {
  const set = new Set();
  (items || []).forEach((s) => {
    if (s.languageType) {
      set.add(`2D ${s.languageType}`);
    } else {
      set.add('2D');
    }
    if (s.roomVariant) {
      set.add(s.roomVariant);
    }
  });
  return sortFormatTags(set);
}

const nationwideMovieTagsCache = new Map();

export async function fetchNationwideMovieFormatTags(movies = [], date) {
  const queryDate = date || formatLocalDateKey(new Date());
  if (USE_MOCK_API || !Array.isArray(movies) || movies.length === 0) {
    return new Map();
  }

  const cached = nationwideMovieTagsCache.get(queryDate);
  if (cached && Date.now() - cached.ts < CACHE_TTL_MS) {
    return cached.map;
  }

  // Chỉ quét các phim đang chiếu / đủ điều kiện có suất trong ngày (bỏ qua Coming Soon chưa đến ngày chiếu)
  const eligible = movies.filter(
    (m) =>
      m?._source === 'live' &&
      (!m.releaseDate || m.releaseDate <= queryDate)
  );

  const tomorrowDate = (() => {
    const [y, m, d] = queryDate.split('-').map(Number);
    return formatLocalDateKey(new Date(y, (m || 1) - 1, (d || 1) + 1));
  })();

  const resultMap = new Map();
  let idx = 0;
  const concurrency = 4;

  const worker = async () => {
    while (true) {
      const cur = idx++;
      if (cur >= eligible.length) return;
      const movie = eligible[cur];
      const key = movie.sku || movie.id;
      if (!key) continue;

      let res = await fetchLiveShowtimesByMovie(key, queryDate);
      if (res.ok && res.items.length === 0) {
        res = await fetchLiveShowtimesByMovie(key, tomorrowDate);
      }

      if (res.ok && res.items.length > 0) {
        const tags = extractFormatTagsFromShowtimes(res.items);
        if (tags.length > 0) {
          if (movie.id) resultMap.set(String(movie.id), tags);
          if (movie.sku) resultMap.set(String(movie.sku), tags);
        }
      }
    }
  };

  await Promise.all(
    Array.from({ length: Math.min(concurrency, eligible.length) }, () => worker())
  );

  nationwideMovieTagsCache.set(queryDate, { ts: Date.now(), map: resultMap });
  return resultMap;
}

export function mergeCinemaFormatTags(baseTags = [], liveTags = []) {
  const merged = new Set([...(baseTags || []), ...(liveTags || [])].filter(Boolean));
  const hasSpecific2DLang = Array.from(merged).some((t) => /^2D\s+.+/i.test(t));
  if (hasSpecific2DLang) {
    merged.delete('2D');
  }
  if (merged.size === 0) {
    merged.add('2D');
  }
  return sortFormatTags(merged);
}

const cinemaFormatTagsBatchCache = new Map();

export async function fetchCinemaFormatTagsBatch(cinemaIds = [], date) {
  const queryDate = date || formatLocalDateKey(new Date());
  if (USE_MOCK_API || !Array.isArray(cinemaIds) || cinemaIds.length === 0) {
    return new Map();
  }

  const tomorrowDate = (() => {
    const [y, m, d] = queryDate.split('-').map(Number);
    return formatLocalDateKey(new Date(y, (m || 1) - 1, (d || 1) + 1));
  })();

  const resultMap = new Map();
  const toFetch = [];

  for (const rawId of cinemaIds) {
    const cid = String(rawId || '').trim();
    if (!cid) continue;
    const cacheKey = `${cid}:${queryDate}`;
    const cached = cinemaFormatTagsBatchCache.get(cacheKey);
    if (cached && Date.now() - cached.ts < CACHE_TTL_MS) {
      if (cached.tags.length > 0) resultMap.set(cid, cached.tags);
    } else {
      toFetch.push(cid);
    }
  }

  let idx = 0;
  const concurrency = 4;
  const worker = async () => {
    while (true) {
      const cur = idx++;
      if (cur >= toFetch.length) return;
      const cid = toFetch[cur];
      let res = await fetchLiveShowtimesByCinema(cid, queryDate);
      if (res.ok && res.items.length === 0) {
        res = await fetchLiveShowtimesByCinema(cid, tomorrowDate);
      }
      const tags = res.ok && res.items.length > 0 ? extractFormatTagsFromShowtimes(res.items) : [];
      cinemaFormatTagsBatchCache.set(`${cid}:${queryDate}`, { ts: Date.now(), tags });
      if (tags.length > 0) {
        resultMap.set(cid, tags);
      }
    }
  };

  if (toFetch.length > 0) {
    await Promise.all(
      Array.from({ length: Math.min(concurrency, toFetch.length) }, () => worker())
    );
  }

  return resultMap;
}

// ============================================================================
// 4. FETCH SEAT MAP & VERIFY SEATS (Nối 81 phòng Hà Nội thật + HAS_REALTIME_SEAT_API)
// ============================================================================

export async function findRealRoomLayout({ cinemaId, cinemaName, roomName } = {}) {
  if (!USE_REAL_ROOM_LAYOUTS || !roomName) return null;
  return resolveRealSeatLayout({ cinemaId, cinemaName, roomName });
}

function normalizeSnapshotSeatStatus(rawStatus, selectable) {
  const status = String(rawStatus || '').trim().toLowerCase();
  if (status.includes('hold') || status.includes('reserved') || status.includes('booking')) {
    return 'holding';
  }
  if (
    status.includes('sold') ||
    status.includes('occupied') ||
    status.includes('unavailable') ||
    status.includes('booked')
  ) {
    return 'sold';
  }
  return selectable === false ? 'sold' : 'available';
}

function adaptPersistedSeatSnapshot(snapshot, baseLayout, showtimeId) {
  const payload = snapshot?.data || snapshot;
  const capturedAt = payload?.retrieved_at || payload?.captured_at || payload?.received_at;
  const retrievedAt = capturedAt ? Date.parse(capturedAt) : NaN;
  if (!Number.isFinite(retrievedAt) || Date.now() - retrievedAt > SEAT_SNAPSHOT_MAX_AGE_MS) {
    return null;
  }

  const sourceSeats = Array.isArray(payload?.seats) ? payload.seats : [];
  const byCode = new Map();
  sourceSeats.forEach((seat) => {
    const code = String(seat?.seat_id || seat?.area_code || seat?.source_seat_id || seat?.label || '').trim();
    if (code) byCode.set(code, seat);
    const label = String(seat?.label || '').trim().toUpperCase();
    if (label) byCode.set(label, seat);
  });
  if (byCode.size === 0) return null;

  const findSourceSeat = (seatCode) =>
    byCode.get(String(seatCode || '').trim()) ||
    byCode.get(String(seatCode || '').trim().toUpperCase()) ||
    null;

  const combineSnapshotSeats = (seatCodes) => {
    const parts = seatCodes.map(findSourceSeat).filter(Boolean);
    if (parts.length !== seatCodes.length) return null;

    const statuses = parts.map((part) =>
      normalizeSnapshotSeatStatus(part.seat_status || part.status || part.source_status, part.is_selectable)
    );
    const status = statuses.includes('sold')
      ? 'sold'
      : statuses.includes('holding')
        ? 'holding'
        : 'available';
    const prices = parts
      .map((part) => Number(part.selling_price ?? part.ktea_price ?? part.original_price ?? part.price))
      .filter(Number.isFinite);
    const originalPrices = parts
      .map((part) => Number(part.original_price ?? part.source_price ?? part.price))
      .filter(Number.isFinite);
    const first = parts[0];
    return {
      ...first,
      status,
      seat_status: status,
      price: prices.length ? Math.max(...prices) : undefined,
      original_price: originalPrices.length ? Math.max(...originalPrices) : undefined,
      source_status: statuses.join(','),
    };
  };

  let matched = 0;
  const seats = baseLayout.seats.map((seat) => {
    const directCode = String(seat.id || '').trim();
    const directLabel = String(seat.label || '').trim().toUpperCase();
    const source =
      findSourceSeat(directCode) ||
      findSourceSeat(directLabel) ||
      (directCode.includes('-')
        ? combineSnapshotSeats(directCode.split('-').map((part) => part.trim()))
        : directLabel.includes('-')
          ? combineSnapshotSeats(directLabel.split('-').map((part) => part.trim()))
          : null);
    if (!source) {
      return {
        ...seat,
        // A valid snapshot that omits a layout seat is safer as blocked than
        // silently presenting that seat as available.
        status: 'sold',
        sourceSeatStatus: 'MISSING_FROM_SNAPSHOT',
      };
    }
    matched += 1;
    const originalPrice = Number(
      source.original_price ?? source.source_price ?? source.price ?? seat.originalPrice
    );
    const sellingPrice = Number(
      source.selling_price ?? source.ktea_price ?? source.original_price ?? source.price ?? seat.kteaPrice
    );
    return {
      ...seat,
      status: normalizeSnapshotSeatStatus(
        source.seat_status || source.status || source.source_status,
        source.is_selectable
      ),
      originalPrice: Number.isFinite(originalPrice) ? originalPrice : seat.originalPrice,
      kteaPrice: Number.isFinite(sellingPrice) ? sellingPrice : seat.kteaPrice,
      sourceSeatStatus: source.seat_status || source.status || source.source_status || null,
      sourceSeatPrice: source.source_price ?? source.price ?? source.original_price ?? null,
    };
  });

  if (matched < Math.max(1, Math.ceil(baseLayout.seats.length * 0.8))) return null;
  return {
    ...baseLayout,
    showtimeId,
    seats,
    fetchedAt: capturedAt,
    seatDataSource: 'delayed_snapshot',
  };
}

async function fetchLatestSeatSnapshot(showtimeId, roomContext = {}, baseLayout) {
  if (!USE_SEAT_SNAPSHOT_SYNC || !showtimeId || !roomContext?.cinemaId || !roomContext?.showDate) {
    return null;
  }
  const query = new URLSearchParams({
    cinema_id: String(roomContext.cinemaId),
    session_id: String(showtimeId),
    show_date: String(roomContext.showDate),
  });
  try {
    const captureResponse = await fetch(`${API_BASE_URL}/seatmap-captures/latest?${query.toString()}`, {
      headers: { Accept: 'application/json' },
    });
    if (captureResponse.ok) {
      const capture = await captureResponse.json();
      const adaptedCapture = adaptPersistedSeatSnapshot(capture, baseLayout, showtimeId);
      if (adaptedCapture) return adaptedCapture;
    }
    const response = await fetch(`${API_BASE_URL}/seatmap-snapshots/latest?${query.toString()}`, {
      headers: { Accept: 'application/json' },
    });
    if (!response.ok) return null;
    const snapshot = await response.json();
    return adaptPersistedSeatSnapshot(snapshot, baseLayout, showtimeId);
  } catch {
    return null;
  }
}

export async function fetchSeatMap(showtimeId, roomContext = {}) {
  const realLayout = await findRealRoomLayout(roomContext);
  const baseLayout = realLayout || getMockSeatLayout('standard');
  const isEvening = /_(1[7-9]|2[0-3])\d{2}$/.test(showtimeId || '');
  const baseOrig = isEvening ? 115000 : 95000;
  const baseKtea = isEvening ? 85000 : 69000;

  const persistedSnapshot = await fetchLatestSeatSnapshot(showtimeId, roomContext, baseLayout);
  if (persistedSnapshot) {
    latestSeatMapStore.set(showtimeId, persistedSnapshot);
    return persistedSnapshot;
  }

  // Khi CHƯA có API ghế realtime: 100% ghế đều trống ('available') để khách thử POV mọi chỗ
  if (!HAS_REALTIME_SEAT_API) {
    const seats = baseLayout.seats.map((seat) => {
      const surchargeOrig =
        seat.type === 'sweetbox' ? baseOrig * 2 + 20000 : seat.type === 'vip' ? baseOrig + 15000 : baseOrig;
      const surchargeKtea =
        seat.type === 'sweetbox' ? baseKtea * 2 + 10000 : seat.type === 'vip' ? baseKtea + 10000 : baseKtea;

      return {
        ...seat,
        status: 'available',
        originalPrice: surchargeOrig,
        kteaPrice: surchargeKtea,
      };
    });

    const layout = {
      ...baseLayout,
      showtimeId,
      defaultSeatCode: baseLayout.defaultSeatCode || 'E5',
      seats,
      fetchedAt: new Date().toISOString(),
    };
    latestSeatMapStore.set(showtimeId, layout);
    return layout;
  }

  if (!USE_MOCK_API) {
    const data = await requestApiJson(`/showtimes/${encodeURIComponent(showtimeId)}/seats`);
    latestSeatMapStore.set(showtimeId, data);
    return data;
  }

  await delay(160);
  const seats = baseLayout.seats.map((seat, idx) => {
    const sHash = hashString(`${showtimeId}_${seat.id}_${idx}`);
    let status = 'available';
    if (seat.id !== 'E5') {
      if (sHash % 10 === 0 || (seat.row === 'E' && sHash % 6 === 0)) {
        status = 'sold';
      } else if (sHash % 19 === 0) {
        status = 'holding';
      }
    }
    const surchargeOrig =
      seat.type === 'sweetbox' ? baseOrig * 2 + 20000 : seat.type === 'vip' ? baseOrig + 15000 : baseOrig;
    const surchargeKtea =
      seat.type === 'sweetbox' ? baseKtea * 2 + 10000 : seat.type === 'vip' ? baseKtea + 10000 : baseKtea;

    return {
      ...seat,
      status,
      originalPrice: surchargeOrig,
      kteaPrice: surchargeKtea,
    };
  });

  const layout = {
    ...baseLayout,
    showtimeId,
    seats,
    fetchedAt: new Date().toISOString(),
  };
  latestSeatMapStore.set(showtimeId, layout);
  return layout;
}

export async function verifySeatsAvailability(showtimeId, seatIds) {
  if (!HAS_REALTIME_SEAT_API) {
    return {
      ok: true,
      unavailableSeats: [],
      unavailableSeatCodes: [],
    };
  }

  if (!USE_MOCK_API) {
    const res = await fetch(`${API_BASE_URL}/showtimes/${encodeURIComponent(showtimeId)}/verify-seats`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ seatIds }),
    });
    if (!res.ok) throw new Error('Không thể kiểm tra tình trạng ghế');
    return res.json();
  }

  await delay(300);
  let layout = latestSeatMapStore.get(showtimeId);
  if (!layout) {
    layout = await fetchSeatMap(showtimeId);
  }

  const unavailableSeats = [];
  (seatIds || []).forEach((id) => {
    const found = layout.seats.find((s) => s.id === id);
    if (!found || found.status !== 'available') {
      unavailableSeats.push({
        id,
        code: found?.code || id,
        status: found?.status || 'sold',
      });
    }
  });

  return {
    ok: unavailableSeats.length === 0,
    unavailableSeats,
    unavailableSeatCodes: unavailableSeats.map((s) => s.code),
  };
}

export function getRawShowtimesForHeat() {
  return SHOWTIMES;
}
