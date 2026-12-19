/**
 * Centralized typed HTTP client for the CGV 3D Booking Assistance FastAPI backend.
 *
 * Enforces:
 * - Backend envelope parsing: `{ data, meta }` on success, `{ error, meta }` on failure.
 * - Request ID preservation from `meta.request_id` and `X-Request-ID` header.
 * - `AbortSignal` support and `cache: "no-store"` support.
 * - Token redaction on all error messages so capability tokens never leak.
 */

import { getFrontendConfig } from "../config/env";
import { redactCapabilityToken } from "../utils/urlRedaction";

export interface ResponseMetaDto {
  readonly request_id: string;
}

export interface ApiEnvelopeDto<T> {
  readonly data: T;
  readonly meta: ResponseMetaDto;
}

export interface ErrorDetailDto {
  readonly code: string;
  readonly message: string;
}

export interface ErrorResponseDto {
  readonly error: ErrorDetailDto;
  readonly meta: ResponseMetaDto;
}

export interface ApiSuccessResult<T> {
  readonly data: T;
  readonly meta: ResponseMetaDto;
  readonly requestId: string;
  readonly status: number;
}

export interface ApiRequestOptions {
  readonly signal?: AbortSignal | undefined;
  readonly cache?: RequestCache | undefined;
  readonly headers?: Readonly<Record<string, string>> | undefined;
  readonly query?: Readonly<Record<string, string | undefined>> | undefined;
}

export class ApiClientError extends Error {
  public readonly status: number;
  public readonly code: string;
  public readonly requestId: string | null;

  constructor(params: {
    readonly status: number;
    readonly code: string;
    readonly message: string;
    readonly requestId: string | null;
  }) {
    const safeMessage = redactCapabilityToken(params.message);
    super(safeMessage);
    this.name = "ApiClientError";
    this.status = params.status;
    this.code = params.code;
    this.requestId = params.requestId;
  }
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

export function isAbortError(
  err: unknown,
  signal?: AbortSignal | undefined,
): boolean {
  if (signal?.aborted) {
    return true;
  }
  return (
    typeof err === "object" &&
    err !== null &&
    "name" in err &&
    (err as { readonly name?: unknown }).name === "AbortError"
  );
}

function extractEnvelopeMeta(body: unknown, headerRequestId: string | null): ResponseMetaDto | null {
  if (isRecord(body) && isRecord(body["meta"])) {
    const reqId = body["meta"]["request_id"];
    if (typeof reqId === "string" && reqId.trim().length > 0) {
      return { request_id: reqId.trim() };
    }
  }
  if (headerRequestId && headerRequestId.trim().length > 0) {
    return { request_id: headerRequestId.trim() };
  }
  return null;
}

export interface ApiClientConfig {
  readonly apiBaseUrl?: string | undefined;
  readonly fetchFn?: typeof fetch | undefined;
}

export class ApiClient {
  private readonly apiBaseUrl: string;
  private readonly fetchFn: typeof fetch;

  constructor(config?: ApiClientConfig) {
    const resolved = getFrontendConfig(
      config?.apiBaseUrl !== undefined ? { apiBaseUrl: config.apiBaseUrl } : undefined,
    );
    this.apiBaseUrl = resolved.apiBaseUrl;
    this.fetchFn =
      config?.fetchFn ?? ((input, init) => globalThis.fetch(input, init));
  }

  public buildUrl(
    path: string,
    query?: Readonly<Record<string, string | undefined>>,
  ): string {
    const normalizedPath = path.startsWith("/") ? path : `/${path}`;
    const base = this.apiBaseUrl ? `${this.apiBaseUrl}${normalizedPath}` : normalizedPath;

    if (!query) {
      return base;
    }

    const searchParams = new URLSearchParams();
    for (const [key, val] of Object.entries(query)) {
      if (val !== undefined) {
        searchParams.append(key, val);
      }
    }
    const qs = searchParams.toString();
    return qs ? `${base}?${qs}` : base;
  }

  public async get<T>(
    path: string,
    options?: ApiRequestOptions,
  ): Promise<ApiSuccessResult<T>> {
    return this.request<T>("GET", path, undefined, options);
  }

  public async post<T, B = unknown>(
    path: string,
    body: B,
    options?: ApiRequestOptions,
  ): Promise<ApiSuccessResult<T>> {
    return this.request<T>("POST", path, body, options);
  }

  public async put<T, B = unknown>(
    path: string,
    body: B,
    options?: ApiRequestOptions,
  ): Promise<ApiSuccessResult<T>> {
    return this.request<T>("PUT", path, body, options);
  }

  public async patch<T, B = unknown>(
    path: string,
    body: B,
    options?: ApiRequestOptions,
  ): Promise<ApiSuccessResult<T>> {
    return this.request<T>("PATCH", path, body, options);
  }

  private async request<T>(
    method: "GET" | "POST" | "PUT" | "PATCH",
    path: string,
    body?: unknown,
    options?: ApiRequestOptions,
  ): Promise<ApiSuccessResult<T>> {
    const url = this.buildUrl(path, options?.query);

    const headers: Record<string, string> = {
      Accept: "application/json",
      ...options?.headers,
    };

    const init: RequestInit = {
      method,
      headers,
    };

    if (options?.signal !== undefined) {
      init.signal = options.signal;
    }
    if (options?.cache !== undefined) {
      init.cache = options.cache;
    }
    if (body !== undefined) {
      headers["Content-Type"] = "application/json";
      init.body = JSON.stringify(body);
    }

    let response: Response;
    try {
      response = await this.fetchFn(url, init);
    } catch (err: unknown) {
      // Preserve AbortError (including cross-realm DOMException or signal.reason) so callers can distinguish cancellation
      if (isAbortError(err, options?.signal)) {
        throw err;
      }
      const message =
        err instanceof Error
          ? redactCapabilityToken(err.message)
          : "Network request failed.";
      throw new ApiClientError({
        status: 0,
        code: "NETWORK_ERROR",
        message,
        requestId: null,
      });
    }

    const headerRequestId =
      response.headers.get("X-Request-ID") ??
      response.headers.get("x-request-id");

    let parsedBody: unknown = null;
    const rawText = await response.text();
    if (rawText.trim().length > 0) {
      try {
        parsedBody = JSON.parse(rawText) as unknown;
      } catch {
        throw new ApiClientError({
          status: response.status,
          code: "INVALID_JSON_RESPONSE",
          message: `Received malformed JSON response (HTTP ${response.status}).`,
          requestId: headerRequestId,
        });
      }
    }

    const meta = extractEnvelopeMeta(parsedBody, headerRequestId);
    const requestId = meta?.request_id ?? headerRequestId ?? null;

    if (!response.ok) {
      if (isRecord(parsedBody) && isRecord(parsedBody["error"])) {
        const errObj = parsedBody["error"];
        const code =
          typeof errObj["code"] === "string" && errObj["code"].trim()
            ? errObj["code"].trim()
            : `HTTP_${response.status}`;
        const message =
          typeof errObj["message"] === "string" && errObj["message"].trim()
            ? errObj["message"].trim()
            : `Request failed with status ${response.status}.`;
        throw new ApiClientError({
          status: response.status,
          code,
          message,
          requestId,
        });
      }

      throw new ApiClientError({
        status: response.status,
        code: `HTTP_${response.status}`,
        message: `Request failed with HTTP status ${response.status}.`,
        requestId,
      });
    }

    // Validate success envelope `{ data, meta }`
    if (!isRecord(parsedBody) || !("data" in parsedBody)) {
      throw new ApiClientError({
        status: response.status,
        code: "INVALID_RESPONSE_ENVELOPE",
        message: "Backend response did not match the expected { data, meta } envelope.",
        requestId,
      });
    }

    const resolvedMeta: ResponseMetaDto = meta ?? {
      request_id: "unknown",
    };

    return {
      data: parsedBody["data"] as T,
      meta: resolvedMeta,
      requestId: resolvedMeta.request_id,
      status: response.status,
    };
  }
}

export const apiClient = new ApiClient();

export function getDefaultApiClient(): ApiClient {
  return apiClient;
}
