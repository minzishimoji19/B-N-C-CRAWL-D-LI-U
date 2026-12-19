/**
 * Validation and date utilities for catalog, showtime selection, and snapshot routes.
 *
 * Enforces strict backend contracts without fabricating data:
 * - ISO date (`YYYY-MM-DD`) validation matching `parse_strict_iso_date` in `src/app/schemas/common.py`.
 * - Vietnam timezone (`Asia/Ho_Chi_Minh`) default calendar date.
 * - Safe HTTP(S) image URL validation for movie posters.
 * - UUID format validation for `/viewer/:snapshotId`.
 */

const ISO_DATE_RE = /^(\d{4})-(\d{2})-(\d{2})$/;
const COMPACT_DATE_RE = /^(\d{4})(\d{2})(\d{2})$/;
const UUID_RE =
  /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

/**
 * Check whether a string is a real calendar date in strict `YYYY-MM-DD` format.
 */
export function isValidIsoDate(value: string | null | undefined): boolean {
  if (typeof value !== "string") {
    return false;
  }
  const match = ISO_DATE_RE.exec(value.trim());
  if (!match) {
    return false;
  }
  const year = Number(match[1]);
  const month = Number(match[2]);
  const day = Number(match[3]);
  if (month < 1 || month > 12 || day < 1 || day > 31) {
    return false;
  }
  const dt = new Date(Date.UTC(year, month - 1, day));
  return (
    dt.getUTCFullYear() === year &&
    dt.getUTCMonth() === month - 1 &&
    dt.getUTCDate() === day
  );
}

/**
 * Return today's calendar date in `Asia/Ho_Chi_Minh` formatted as `YYYY-MM-DD`.
 */
export function getDefaultVietnamIsoDate(now: Date = new Date()): string {
  try {
    const formatter = new Intl.DateTimeFormat("en-CA", {
      timeZone: "Asia/Ho_Chi_Minh",
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
    });
    const formatted = formatter.format(now);
    if (isValidIsoDate(formatted)) {
      return formatted;
    }
  } catch {
    // Fallback to UTC+7 offset calculation if Intl timeZone is unavailable
  }
  const vnMillis = now.getTime() + 7 * 60 * 60 * 1000;
  const vnDate = new Date(vnMillis);
  const y = vnDate.getUTCFullYear();
  const m = String(vnDate.getUTCMonth() + 1).padStart(2, "0");
  const d = String(vnDate.getUTCDate()).padStart(2, "0");
  return `${y}-${m}-${d}`;
}

/**
 * Resolve the authoritative `YYYY-MM-DD` show_date for `POST /api/v1/seatmap-snapshots`.
 * Uses `showtimeShowDate` if it is already valid `YYYY-MM-DD` or `YYYYMMDD`;
 * otherwise falls back to the validated `queryDate` returned by the showtimes endpoint.
 */
export function resolveAuthoritativeShowDate(
  showtimeShowDate: string | null | undefined,
  queryDate: string,
): string {
  if (typeof showtimeShowDate === "string") {
    const trimmed = showtimeShowDate.trim();
    if (isValidIsoDate(trimmed)) {
      return trimmed;
    }
    const compact = COMPACT_DATE_RE.exec(trimmed);
    if (compact) {
      const candidate = `${compact[1]}-${compact[2]}-${compact[3]}`;
      if (isValidIsoDate(candidate)) {
        return candidate;
      }
    }
  }
  return queryDate.trim();
}

/**
 * Validate whether a string is a syntactically valid UUID.
 */
export function isValidUuid(value: string | null | undefined): boolean {
  if (typeof value !== "string") {
    return false;
  }
  return UUID_RE.test(value.trim());
}

/**
 * Validate that a movie poster URL is an explicit http/https URL before rendering `<img>`.
 */
export function isValidHttpImageUrl(
  url: string | null | undefined,
): url is string {
  if (typeof url !== "string") {
    return false;
  }
  const trimmed = url.trim();
  if (trimmed.length === 0) {
    return false;
  }
  try {
    const parsed = new URL(trimmed);
    return parsed.protocol === "http:" || parsed.protocol === "https:";
  } catch {
    return false;
  }
}

/**
 * Format an ISO UTC datetime string into Vietnam datetime display (e.g. "17:30 30/11/2026").
 */
export function formatUtcToVietnamDateTime(
  isoString: string | null | undefined,
): string {
  if (!isoString) {
    return "-";
  }
  try {
    const dt = new Date(isoString);
    if (isNaN(dt.getTime())) {
      return isoString;
    }
    return new Intl.DateTimeFormat("vi-VN", {
      timeZone: "Asia/Ho_Chi_Minh",
      hour: "2-digit",
      minute: "2-digit",
      day: "2-digit",
      month: "2-digit",
      year: "numeric",
      hour12: false,
    }).format(dt);
  } catch {
    return isoString;
  }
}
