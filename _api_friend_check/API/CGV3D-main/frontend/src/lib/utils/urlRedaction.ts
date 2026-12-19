/**
 * URL security utilities for capability-protected 3D room model asset URLs
 * and log/error message token redaction.
 */

import {
  DEFAULT_LOCAL_API_ORIGIN,
  EXPECTED_ASSET_PATH_PREFIX,
} from "../config/env";

const TOKEN_QUERY_PARAM_REGEX = /([?&]token=)[^&\s"'#]+/gi;

/**
 * Redact any `?token=...` or `&token=...` capability token query parameter
 * from a URL, log message, or error string.
 */
export function redactCapabilityToken(input: string): string {
  if (!input || !input.toLowerCase().includes("token=")) {
    return input;
  }
  return input.replace(TOKEN_QUERY_PARAM_REGEX, "$1[REDACTED]");
}

export class InvalidAssetUrlError extends Error {
  public readonly code = "INVALID_ASSET_URL";

  constructor(message: string) {
    super(message);
    this.name = "InvalidAssetUrlError";
  }
}

/**
 * Validate and resolve a relative backend viewer `asset_url` against the configured API origin.
 *
 * Security Rules:
 * 1. Only accepts paths starting with `/api/v1/assets/room-model-versions/`.
 * 2. Rejects path traversal (`..`), protocol-relative URLs (`//`), or untrusted external origins.
 * 3. Preserves query parameters (including `?token=...`) verbatim without re-encoding or mutating.
 */
export function resolveViewerAssetUrl(
  rawAssetUrl: string,
  apiOrigin: string = DEFAULT_LOCAL_API_ORIGIN,
): string {
  if (typeof rawAssetUrl !== "string") {
    throw new InvalidAssetUrlError("Asset URL must be a string.");
  }

  const trimmed = rawAssetUrl.trim();
  if (!trimmed) {
    throw new InvalidAssetUrlError("Asset URL must not be empty.");
  }

  if (trimmed.startsWith("//") || trimmed.includes("..")) {
    throw new InvalidAssetUrlError(
      "Asset URL contains forbidden path traversal or protocol-relative prefix.",
    );
  }

  const normalizedOrigin = apiOrigin.trim().replace(/\/+$/, "");
  if (!normalizedOrigin) {
    throw new InvalidAssetUrlError("API origin must not be empty.");
  }

  let parsedOrigin: URL;
  try {
    parsedOrigin = new URL(normalizedOrigin);
  } catch {
    throw new InvalidAssetUrlError("Configured API origin is not a valid URL.");
  }

  if (parsedOrigin.protocol !== "http:" && parsedOrigin.protocol !== "https:") {
    throw new InvalidAssetUrlError(
      "Configured API origin must use http: or https: protocol.",
    );
  }

  // Case 1: Relative backend path (standard ViewerService output)
  if (trimmed.startsWith("/")) {
    const qIndex = trimmed.indexOf("?");
    const hashIndex = trimmed.indexOf("#");
    if (hashIndex !== -1) {
      throw new InvalidAssetUrlError("Asset URL must not contain URL fragments.");
    }

    const pathOnly = qIndex === -1 ? trimmed : trimmed.slice(0, qIndex);
    if (!pathOnly.startsWith(EXPECTED_ASSET_PATH_PREFIX)) {
      throw new InvalidAssetUrlError(
        `Asset URL path must start with '${EXPECTED_ASSET_PATH_PREFIX}'.`,
      );
    }

    const versionSegment = pathOnly.slice(EXPECTED_ASSET_PATH_PREFIX.length);
    if (!versionSegment || versionSegment.includes("/")) {
      throw new InvalidAssetUrlError(
        "Asset URL must specify a single room model version identifier segment.",
      );
    }

    // Concatenate directly with origin so query parameters are preserved character-for-character
    return `${parsedOrigin.origin}${trimmed}`;
  }

  // Case 2: Already absolute URL — only permitted if its origin matches the configured API origin
  let parsedUrl: URL;
  try {
    parsedUrl = new URL(trimmed);
  } catch {
    throw new InvalidAssetUrlError(
      `Asset URL must be a relative path starting with '${EXPECTED_ASSET_PATH_PREFIX}'.`,
    );
  }

  if (parsedUrl.origin !== parsedOrigin.origin) {
    throw new InvalidAssetUrlError(
      "External asset URL origin does not match configured backend API origin.",
    );
  }
  if (parsedUrl.hash) {
    throw new InvalidAssetUrlError("Asset URL must not contain URL fragments.");
  }
  if (!parsedUrl.pathname.startsWith(EXPECTED_ASSET_PATH_PREFIX)) {
    throw new InvalidAssetUrlError(
      `Asset URL path must start with '${EXPECTED_ASSET_PATH_PREFIX}'.`,
    );
  }

  const versionSegment = parsedUrl.pathname.slice(
    EXPECTED_ASSET_PATH_PREFIX.length,
  );
  if (!versionSegment || versionSegment.includes("/")) {
    throw new InvalidAssetUrlError(
      "Asset URL must specify a single room model version identifier segment.",
    );
  }

  return trimmed;
}
