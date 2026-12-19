import { describe, expect, it, vi } from "vitest";
import {
  fetchCinemas,
  fetchMovies,
} from "../src/features/catalog/api/catalogApi";
import {
  fetchShowtimesByCinema,
  fetchShowtimesByMovie,
} from "../src/features/showtimes/api/showtimesApi";
import {
  fetchStaticRoomLayouts,
  resolveStaticRoomLayoutFromApi,
} from "../src/features/viewer/api/roomLayoutsApi";
import { ApiClient, ApiClientError } from "../src/lib/api/apiClient";
import {
  InvalidAssetUrlError,
  redactCapabilityToken,
  resolveViewerAssetUrl,
} from "../src/lib/utils/urlRedaction";
import {
  SAMPLE_CINEMAS_RESPONSE,
  SAMPLE_MOVIES_RESPONSE,
  SAMPLE_ROOM_LAYOUT_RESOLVE_RESPONSE,
  SAMPLE_ROOM_LAYOUTS_RESPONSE,
  SAMPLE_SHOWTIMES_RESPONSE,
} from "./fixtures/backendFixtures";

function createJsonResponse(
  body: unknown,
  status: number = 200,
  headers?: Record<string, string>,
): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: {
      "Content-Type": "application/json",
      ...headers,
    },
  });
}

describe("API Client, Envelope Handling & Static Layout Endpoints", () => {
  it("parses success envelope { data, meta } and propagates request_id", async () => {
    const mockFetch = vi
      .fn<typeof fetch>()
      .mockResolvedValue(
        createJsonResponse(SAMPLE_CINEMAS_RESPONSE, 200, {
          "X-Request-ID": "hdr-req-999",
        }),
      );

    const client = new ApiClient({
      apiBaseUrl: "http://localhost:8000",
      fetchFn: mockFetch,
    });

    const res = await fetchCinemas({ client });
    expect(res.status).toBe(200);
    expect(res.requestId).toBe("req-cinemas-001");
    expect(res.data.total).toBe(1);
    expect(res.data.items[0]?.cinema_id).toBe("006");
  });

  it("falls back to X-Request-ID header when meta.request_id is absent", async () => {
    const mockFetch = vi.fn<typeof fetch>().mockResolvedValue(
      createJsonResponse(
        {
          data: SAMPLE_MOVIES_RESPONSE.data,
        },
        200,
        { "X-Request-ID": "fallback-header-id-123" },
      ),
    );

    const client = new ApiClient({
      apiBaseUrl: "http://localhost:8000",
      fetchFn: mockFetch,
    });

    const res = await fetchMovies({ client });
    expect(res.requestId).toBe("fallback-header-id-123");
    expect(res.data.items[0]?.sku).toBe("MOV_101");
  });

  it("parses error envelope { error, meta } into typed ApiClientError", async () => {
    const mockFetch = vi.fn<typeof fetch>().mockResolvedValue(
      createJsonResponse(
        {
          error: {
            code: "ROOM_LAYOUT_NOT_FOUND",
            message: "Static room layout 'missing' was not found.",
          },
          meta: {
            request_id: "req-err-404",
          },
        },
        404,
      ),
    );

    const client = new ApiClient({
      apiBaseUrl: "http://localhost:8000",
      fetchFn: mockFetch,
    });

    await expect(
      client.get("/api/v1/room-layouts/missing"),
    ).rejects.toSatisfy((err: unknown) => {
      expect(err).toBeInstanceOf(ApiClientError);
      const apiErr = err as ApiClientError;
      expect(apiErr.status).toBe(404);
      expect(apiErr.code).toBe("ROOM_LAYOUT_NOT_FOUND");
      expect(apiErr.message).toBe(
        "Static room layout 'missing' was not found.",
      );
      expect(apiErr.requestId).toBe("req-err-404");
      return true;
    });
  });

  it("propagates AbortSignal cancellation cleanly", async () => {
    const controller = new AbortController();

    const mockFetch = vi.fn<typeof fetch>().mockImplementation((_url, init) => {
      return new Promise((_resolve, reject) => {
        if (init?.signal?.aborted) {
          const abortErr = new Error("The operation was aborted.");
          abortErr.name = "AbortError";
          reject(abortErr);
          return;
        }
        init?.signal?.addEventListener("abort", () => {
          const abortErr = new Error("The operation was aborted.");
          abortErr.name = "AbortError";
          reject(abortErr);
        });
      });
    });

    const client = new ApiClient({
      apiBaseUrl: "http://localhost:8000",
      fetchFn: mockFetch,
    });

    const promise = fetchCinemas({ client, signal: controller.signal });
    controller.abort();

    await expect(promise).rejects.toSatisfy((err: unknown) => {
      expect(err).toBeInstanceOf(Error);
      expect((err as Error).name).toBe("AbortError");
      return true;
    });
  });

  it("supports showtime and static room-layout endpoints without snapshot calls", async () => {
    const mockFetch = vi
      .fn<typeof fetch>()
      .mockResolvedValueOnce(createJsonResponse(SAMPLE_SHOWTIMES_RESPONSE, 200))
      .mockResolvedValueOnce(createJsonResponse(SAMPLE_SHOWTIMES_RESPONSE, 200))
      .mockResolvedValueOnce(
        createJsonResponse(SAMPLE_ROOM_LAYOUTS_RESPONSE, 200),
      )
      .mockResolvedValueOnce(
        createJsonResponse(SAMPLE_ROOM_LAYOUT_RESOLVE_RESPONSE, 200),
      );

    const client = new ApiClient({
      apiBaseUrl: "http://localhost:8000",
      fetchFn: mockFetch,
    });

    await fetchShowtimesByCinema("006", "2026-11-23", { client });
    expect(mockFetch.mock.calls[0]?.[0]).toBe(
      "http://localhost:8000/api/v1/showtimes/by-cinema/006?date=2026-11-23",
    );

    await fetchShowtimesByMovie("MOV_101", "2026-11-23", { client });
    expect(mockFetch.mock.calls[1]?.[0]).toBe(
      "http://localhost:8000/api/v1/showtimes/by-movie/MOV_101?date=2026-11-23",
    );

    const layouts = await fetchStaticRoomLayouts({ client });
    expect(layouts.data.total).toBe(1);
    expect(layouts.data.items[0]?.layout_id).toBe("standard-auditorium");
    expect(mockFetch.mock.calls[2]?.[0]).toBe(
      "http://localhost:8000/api/v1/room-layouts",
    );

    const resolved = await resolveStaticRoomLayoutFromApi(
      { cinemaId: "006", roomName: "Cinema 1", formatName: "2D" },
      { client },
    );
    expect(resolved.data.matched_rule).toBe("DEFAULT_STANDARD");
    expect(mockFetch.mock.calls[3]?.[0]).toBe(
      "http://localhost:8000/api/v1/room-layouts/resolve?cinema_id=006&room_name=Cinema+1&format_name=2D",
    );
  });

  it("validates relative asset URLs and redacts capability tokens", () => {
    const rawRelative =
      "/api/v1/assets/room-model-versions/990e8400-e29b-41d4-a716-446655440004?token=abc.123_XYZ-987~sig";
    const resolved = resolveViewerAssetUrl(
      rawRelative,
      "http://localhost:8000",
    );
    expect(resolved).toBe(
      "http://localhost:8000/api/v1/assets/room-model-versions/990e8400-e29b-41d4-a716-446655440004?token=abc.123_XYZ-987~sig",
    );

    expect(() =>
      resolveViewerAssetUrl("/api/v1/admin/rooms/123", "http://localhost:8000"),
    ).toThrow(InvalidAssetUrlError);

    expect(() =>
      resolveViewerAssetUrl(
        "https://evil.example.com/api/v1/assets/room-model-versions/990e8400?token=123",
        "http://localhost:8000",
      ),
    ).toThrow(InvalidAssetUrlError);

    const raw =
      "Failed to fetch http://localhost:8000/api/v1/assets/room-model-versions/123?token=super_secret_hmac_token&foo=bar";
    const redacted = redactCapabilityToken(raw);
    expect(redacted).not.toContain("super_secret_hmac_token");
    expect(redacted).toContain("token=[REDACTED]&foo=bar");
  });
});
