/**
 * Frontend runtime configuration and backend API defaults.
 * Never store admin keys, capability secrets, or CGV credentials in frontend config.
 */

export const DEFAULT_LOCAL_API_ORIGIN = "http://localhost:8000";
export const API_V1_PREFIX = "/api/v1";
export const EXPECTED_ASSET_PATH_PREFIX = "/api/v1/assets/room-model-versions/";

export interface FrontendConfig {
  /**
   * Optional explicit backend origin (e.g. "http://localhost:8000").
   * When empty (""), relative "/api/v1/..." paths are used so Vite dev proxy
   * or same-origin reverse proxy handles routing.
   */
  readonly apiBaseUrl: string;
  /**
   * Resolved origin used when converting relative asset URLs to absolute URLs.
   */
  readonly assetOrigin: string;
}

function readViteApiBaseUrl(): string {
  try {
    const raw = import.meta.env?.["VITE_API_BASE_URL"];
    if (typeof raw === "string") {
      return raw.trim().replace(/\/+$/, "");
    }
  } catch {
    // Fallback outside Vite environment
  }
  return "";
}

export function getFrontendConfig(overrides?: {
  readonly apiBaseUrl?: string;
}): FrontendConfig {
  const configured =
    overrides?.apiBaseUrl !== undefined
      ? overrides.apiBaseUrl.trim().replace(/\/+$/, "")
      : readViteApiBaseUrl();

  const assetOrigin = configured || DEFAULT_LOCAL_API_ORIGIN;

  return {
    apiBaseUrl: configured,
    assetOrigin,
  };
}
