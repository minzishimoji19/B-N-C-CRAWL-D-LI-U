/**
 * Centralized Zalo Contact Configuration & Message Builder (`zaloConfig.ts`).
 *
 * Centralizes:
 * - Zalo contact URL / identifier (`VITE_ZALO_CONTACT_URL`, `VITE_ZALO_ID`)
 * - Provider display name (`VITE_ZALO_DISPLAY_NAME`)
 * - Primary CTA text (`VITE_ZALO_CTA_TEXT`, defaults to "LIÊN HỆ ĐẶT VÉ QUA ZALO")
 * - Message template & proper URL encoding
 * - Honest deep-link & fallback behavior (never auto-sends; never assumes all Zalo links prefill text)
 */

import type { StaticSeat } from "../../viewer/layout/staticCinemaLayout";
import { SEAT_CATEGORY_LABELS } from "../../viewer/selection/userSeatSelection";

export const DEFAULT_ZALO_CTA_TEXT = "LIÊN HỆ ĐẶT VÉ QUA ZALO";
export const DEFAULT_ZALO_DISPLAY_NAME = "Người cung cấp vé CGV3D";

export const DEFAULT_ZALO_MESSAGE_TEMPLATE = [
  "Xin chào, tôi muốn đặt vé với thông tin:",
  "",
  "Rạp: {{cinemaName}}",
  "Phim: {{movieTitle}}",
  "Ngày chiếu: {{showDate}}",
  "Giờ chiếu: {{showTime}}",
  "Phòng: {{roomName}}",
  "Ghế mong muốn: {{selectedSeats}}",
].join("\n");

const PLACEHOLDER_TOKENS = [
  "YOUR_ZALO",
  "PLACEHOLDER",
  "CHANGE_ME",
  "EXAMPLE",
  "<",
  ">",
] as const;

const SAFE_ZALO_ID_RE = /^[A-Za-z0-9._+-]{3,64}$/;

export interface ZaloContactEnvInput {
  readonly contactUrl?: string | undefined;
  readonly zaloId?: string | undefined;
  readonly displayName?: string | undefined;
  readonly ctaText?: string | undefined;
  readonly messageQueryParam?: string | undefined;
  readonly messageTemplate?: string | undefined;
}

export interface ZaloContactConfig {
  readonly isConfigured: boolean;
  readonly baseContactUrl: string | null;
  readonly zaloId: string | null;
  readonly displayName: string;
  readonly ctaText: string;
  /** Optional query param key (e.g. "text") when URL prefill hint is enabled; empty string disables query param */
  readonly messageQueryParam: string;
  readonly messageTemplate: string;
  readonly configurationNotice: string | null;
}

export interface ZaloBookingMessageInput {
  readonly cinemaName: string;
  readonly movieTitle: string;
  readonly showDate: string;
  readonly showTime: string;
  readonly roomName?: string | null | undefined;
  readonly selectedSeats: readonly StaticSeat[];
}

export interface BuiltZaloContactLink {
  readonly isConfigured: boolean;
  readonly href: string | null;
  readonly baseHref: string | null;
  readonly message: string;
  readonly encodedMessage: string;
}

function isPlaceholderValue(raw: string): boolean {
  const upper = raw.trim().toUpperCase();
  if (!upper) {
    return true;
  }
  return PLACEHOLDER_TOKENS.some((token) => upper.includes(token));
}

function isValidZaloUrl(rawUrl: string): boolean {
  const trimmed = rawUrl.trim();
  if (!trimmed || isPlaceholderValue(trimmed)) {
    return false;
  }
  try {
    const parsed = new URL(trimmed);
    return (
      (parsed.protocol === "https:" ||
        parsed.protocol === "http:" ||
        parsed.protocol === "zalo:") &&
      parsed.pathname !== "/"
    );
  } catch {
    return false;
  }
}

function readEnvString(key: string): string {
  try {
    const val = import.meta.env?.[key];
    return typeof val === "string" ? val.trim() : "";
  } catch {
    return "";
  }
}

export function getZaloContactConfig(
  overrides?: ZaloContactEnvInput,
): ZaloContactConfig {
  const rawUrl =
    overrides?.contactUrl !== undefined
      ? overrides.contactUrl.trim()
      : readEnvString("VITE_ZALO_CONTACT_URL");
  const rawId =
    overrides?.zaloId !== undefined
      ? overrides.zaloId.trim()
      : readEnvString("VITE_ZALO_ID");
  const rawDisplayName =
    overrides?.displayName !== undefined
      ? overrides.displayName.trim()
      : readEnvString("VITE_ZALO_DISPLAY_NAME");
  const rawCtaText =
    overrides?.ctaText !== undefined
      ? overrides.ctaText.trim()
      : readEnvString("VITE_ZALO_CTA_TEXT");
  const rawQueryParam =
    overrides?.messageQueryParam !== undefined
      ? overrides.messageQueryParam.trim()
      : readEnvString("VITE_ZALO_MESSAGE_QUERY_PARAM");
  const messageTemplate =
    overrides?.messageTemplate?.trim() || DEFAULT_ZALO_MESSAGE_TEMPLATE;

  const displayName = rawDisplayName || DEFAULT_ZALO_DISPLAY_NAME;
  const ctaText = rawCtaText || DEFAULT_ZALO_CTA_TEXT;
  const messageQueryParam = rawQueryParam;

  const cleanZaloId =
    rawId && !isPlaceholderValue(rawId) && SAFE_ZALO_ID_RE.test(rawId)
      ? rawId
      : null;

  let baseContactUrl: string | null = null;
  if (rawUrl && isValidZaloUrl(rawUrl)) {
    baseContactUrl = rawUrl.replace(/\/+$/, "");
  } else if (cleanZaloId) {
    baseContactUrl = `https://zalo.me/${encodeURIComponent(cleanZaloId)}`;
  }

  const isConfigured = baseContactUrl !== null;
  const configurationNotice = isConfigured
    ? null
    : "Chưa cấu hình liên kết Zalo của người cung cấp vé (VITE_ZALO_CONTACT_URL hoặc VITE_ZALO_ID). Bạn vẫn có thể sao chép nội dung đặt vé bên dưới để gửi trực tiếp qua Zalo.";

  return {
    isConfigured,
    baseContactUrl,
    zaloId: cleanZaloId,
    displayName,
    ctaText,
    messageQueryParam,
    messageTemplate,
    configurationNotice,
  };
}

export function formatZaloSeatList(seats: readonly StaticSeat[]): string {
  if (seats.length === 0) {
    return "Chưa chọn ghế";
  }
  return seats
    .map(
      (seat) =>
        `${seat.displayLabel} (${SEAT_CATEGORY_LABELS[seat.seatType]})`,
    )
    .join(", ");
}

export function formatZaloBookingMessage(
  input: ZaloBookingMessageInput,
  template: string = DEFAULT_ZALO_MESSAGE_TEMPLATE,
): string {
  const roomDisplay =
    input.roomName && input.roomName.trim().length > 0
      ? input.roomName.trim()
      : "Theo suất chiếu";
  const seatsDisplay = formatZaloSeatList(input.selectedSeats);

  return template
    .replace(/\{\{cinemaName\}\}/g, input.cinemaName.trim())
    .replace(/\{\{movieTitle\}\}/g, input.movieTitle.trim())
    .replace(/\{\{showDate\}\}/g, input.showDate.trim())
    .replace(/\{\{showTime\}\}/g, input.showTime.trim())
    .replace(/\{\{roomName\}\}/g, roomDisplay)
    .replace(/\{\{selectedSeats\}\}/g, seatsDisplay)
    .replace(/\{\{seatCount\}\}/g, String(input.selectedSeats.length));
}

export function buildZaloContactLink(
  config: ZaloContactConfig,
  input: ZaloBookingMessageInput,
): BuiltZaloContactLink {
  const message = formatZaloBookingMessage(input, config.messageTemplate);
  const encodedMessage = encodeURIComponent(message);

  if (!config.isConfigured || !config.baseContactUrl) {
    return {
      isConfigured: false,
      href: null,
      baseHref: null,
      message,
      encodedMessage,
    };
  }

  let href = config.baseContactUrl;

  // Support explicit {{message}} token in custom deep-link URLs or optional query parameter encoding
  if (href.includes("{{message}}")) {
    href = href.replace(/\{\{message\}\}/g, encodedMessage);
  } else if (config.messageQueryParam.length > 0) {
    const separator = href.includes("?") ? "&" : "?";
    href = `${href}${separator}${encodeURIComponent(config.messageQueryParam)}=${encodedMessage}`;
  }

  return {
    isConfigured: true,
    href,
    baseHref: config.baseContactUrl,
    message,
    encodedMessage,
  };
}
