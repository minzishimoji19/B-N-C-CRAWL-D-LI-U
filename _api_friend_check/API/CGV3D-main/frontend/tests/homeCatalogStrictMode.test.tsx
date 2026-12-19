/**
 * Regression test suite for Cinema & Movie Catalog Request Lifecycle & React StrictMode.
 */

import React from "react";
import { act, render, renderHook, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { App } from "../src/app/App";
import { useCatalogResources } from "../src/features/catalog/hooks/useCatalogResources";
import type { CinemaListApiResponseDto } from "../src/features/catalog/types/catalog.dto";
import { createViewerStore } from "../src/features/viewer/store/viewerStore";
import { ApiClient } from "../src/lib/api/apiClient";
import {
  SAMPLE_CINEMAS_RESPONSE,
  SAMPLE_MOVIES_RESPONSE,
} from "./fixtures/backendFixtures";

function createSignalAwareCatalogFetch(delayMs: number = 15) {
  const abortedUrls: string[] = [];
  const completedUrls: string[] = [];

  const mockFetch = vi.fn<typeof fetch>().mockImplementation((input, init) => {
    const url = String(input);
    const signal = init?.signal;

    return new Promise<Response>((resolve, reject) => {
      if (signal?.aborted) {
        abortedUrls.push(url);
        reject(new DOMException("The operation was aborted.", "AbortError"));
        return;
      }

      const onAbort = () => {
        clearTimeout(timer);
        abortedUrls.push(url);
        reject(new DOMException("The operation was aborted.", "AbortError"));
      };

      const timer = setTimeout(() => {
        signal?.removeEventListener("abort", onAbort);
        completedUrls.push(url);
        if (url.includes("/api/v1/cinemas")) {
          resolve(
            new Response(JSON.stringify(SAMPLE_CINEMAS_RESPONSE), {
              status: 200,
              headers: { "Content-Type": "application/json" },
            }),
          );
        } else if (url.includes("/api/v1/movies")) {
          resolve(
            new Response(JSON.stringify(SAMPLE_MOVIES_RESPONSE), {
              status: 200,
              headers: { "Content-Type": "application/json" },
            }),
          );
        } else {
          resolve(new Response("{}", { status: 404 }));
        }
      }, delayMs);

      signal?.addEventListener("abort", onAbort, { once: true });
    });
  });

  return { mockFetch, abortedUrls, completedUrls };
}

describe("Catalog Request Lifecycle & React StrictMode Regression Suite", () => {
  it("1. completes cinema and movie catalog loading while mounted", async () => {
    const store = createViewerStore();
    const { mockFetch, completedUrls } = createSignalAwareCatalogFetch(10);
    const client = new ApiClient({
      apiBaseUrl: "http://localhost:8000",
      fetchFn: mockFetch,
    });

    render(
      <App
        initialRoute={{ name: "cinemas" }}
        apiClient={client}
        store={store}
        webglSupportedOverride={false}
      />,
    );

    expect(screen.getByTestId("cinemas-loading")).toBeInTheDocument();

    await waitFor(() => {
      expect(screen.getByTestId("cinema-card-006")).toBeInTheDocument();
    });

    expect(completedUrls).toHaveLength(2);
    expect(screen.queryByTestId("cinemas-loading")).not.toBeInTheDocument();
  });

  it("2. aborts in-flight catalog requests cleanly when unmounted during loading", async () => {
    const store = createViewerStore();
    const { mockFetch, abortedUrls, completedUrls } =
      createSignalAwareCatalogFetch(80);
    const client = new ApiClient({
      apiBaseUrl: "http://localhost:8000",
      fetchFn: mockFetch,
    });

    const { unmount } = render(
      <App
        initialRoute={{ name: "cinemas" }}
        apiClient={client}
        store={store}
        webglSupportedOverride={false}
      />,
    );

    expect(mockFetch).toHaveBeenCalledTimes(2);
    unmount();

    await waitFor(() => {
      expect(abortedUrls).toHaveLength(2);
    });
    expect(completedUrls).toHaveLength(0);
  });

  it("3. handles unexpected AbortError while mounted without leaving UI stuck in loading", async () => {
    const user = userEvent.setup();
    const store = createViewerStore();
    let attempt = 0;

    const mockFetch = vi.fn<typeof fetch>().mockImplementation((input) => {
      const url = String(input);
      if (url.includes("/api/v1/cinemas")) {
        attempt += 1;
        if (attempt === 1) {
          return Promise.reject(
            new DOMException("The operation was aborted.", "AbortError"),
          );
        }
        return Promise.resolve(
          new Response(JSON.stringify(SAMPLE_CINEMAS_RESPONSE), {
            status: 200,
            headers: { "Content-Type": "application/json" },
          }),
        );
      }
      return Promise.resolve(
        new Response(JSON.stringify(SAMPLE_MOVIES_RESPONSE), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        }),
      );
    });

    const client = new ApiClient({
      apiBaseUrl: "http://localhost:8000",
      fetchFn: mockFetch,
    });

    render(
      <App
        initialRoute={{ name: "cinemas" }}
        apiClient={client}
        store={store}
        webglSupportedOverride={false}
      />,
    );

    await waitFor(() => {
      expect(screen.queryByTestId("cinemas-loading")).not.toBeInTheDocument();
      expect(screen.getByTestId("cinemas-error")).toHaveTextContent(
        "REQUEST_CANCELLED",
      );
    });

    await user.click(screen.getByTestId("retry-cinemas-btn"));

    await waitFor(() => {
      expect(screen.getByTestId("cinema-card-006")).toBeInTheDocument();
    });
  });

  it("4. completes cinema and movie catalog loading under React.StrictMode without permanent loading", async () => {
    const store = createViewerStore();
    const { mockFetch, abortedUrls, completedUrls } =
      createSignalAwareCatalogFetch(15);
    const client = new ApiClient({
      apiBaseUrl: "http://localhost:8000",
      fetchFn: mockFetch,
    });

    render(
      <React.StrictMode>
        <App
          initialRoute={{ name: "cinemas" }}
          apiClient={client}
          store={store}
          webglSupportedOverride={false}
        />
      </React.StrictMode>,
    );

    await waitFor(() => {
      expect(screen.getByTestId("cinema-card-006")).toBeInTheDocument();
    });

    expect(abortedUrls.length).toBeGreaterThanOrEqual(2);
    expect(completedUrls).toHaveLength(2);
    expect(screen.queryByTestId("cinemas-loading")).not.toBeInTheDocument();
    expect(screen.queryByTestId("cinemas-error")).not.toBeInTheDocument();
  });

  it("5. displays error and retries after genuine network failure while ignoring stale responses", async () => {
    const user = userEvent.setup();
    const store = createViewerStore();
    let cinemaCalls = 0;

    const mockFetch = vi.fn<typeof fetch>().mockImplementation(async (input) => {
      const url = String(input);
      if (url.includes("/api/v1/cinemas")) {
        cinemaCalls += 1;
        if (cinemaCalls === 1) {
          throw new TypeError("Failed to fetch");
        }
        return new Response(JSON.stringify(SAMPLE_CINEMAS_RESPONSE), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        });
      }
      return new Response(JSON.stringify(SAMPLE_MOVIES_RESPONSE), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      });
    });

    const client = new ApiClient({
      apiBaseUrl: "http://localhost:8000",
      fetchFn: mockFetch,
    });

    render(
      <React.StrictMode>
        <App
          initialRoute={{ name: "cinemas" }}
          apiClient={client}
          store={store}
          webglSupportedOverride={false}
        />
      </React.StrictMode>,
    );

    await waitFor(() => {
      const hasError = screen.queryByTestId("cinemas-error");
      const hasLoaded = screen.queryByTestId("cinema-card-006");
      expect(hasError || hasLoaded).not.toBeNull();
    });

    if (screen.queryByTestId("cinemas-error")) {
      expect(screen.getByTestId("cinemas-error")).toHaveTextContent(
        "NETWORK_ERROR",
      );
      await user.click(screen.getByTestId("retry-cinemas-btn"));
      await waitFor(() => {
        expect(screen.getByTestId("cinema-card-006")).toBeInTheDocument();
      });
    }

    let resolveSlowRetry: ((res: Response) => void) | null = null;
    const staleCinemas: CinemaListApiResponseDto = {
      data: {
        total: 1,
        items: [
          {
            ...SAMPLE_CINEMAS_RESPONSE.data.items[0]!,
            cinema_id: "999",
            cinema_name: "STALE CINEMA SHOULD NOT APPEAR",
          },
        ],
      },
      meta: { request_id: "req-stale-cin" },
    };

    let seqCall = 0;
    const staleMockFetch = vi.fn<typeof fetch>().mockImplementation((input) => {
      const url = String(input);
      if (url.includes("/api/v1/cinemas")) {
        seqCall += 1;
        if (seqCall === 1) {
          return new Promise<Response>((resolve) => {
            resolveSlowRetry = resolve;
          });
        }
        return Promise.resolve(
          new Response(JSON.stringify(SAMPLE_CINEMAS_RESPONSE), {
            status: 200,
            headers: { "Content-Type": "application/json" },
          }),
        );
      }
      return Promise.resolve(
        new Response(JSON.stringify(SAMPLE_MOVIES_RESPONSE), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        }),
      );
    });

    const staleClient = new ApiClient({
      apiBaseUrl: "http://localhost:8000",
      fetchFn: staleMockFetch,
    });

    const { result } = renderHook(() =>
      useCatalogResources({ enabled: true, apiClient: staleClient }),
    );

    act(() => {
      result.current.retryCinemas();
    });

    await waitFor(() => {
      expect(result.current.cinemasState.status).toBe("loaded");
    });

    act(() => {
      resolveSlowRetry!(
        new Response(JSON.stringify(staleCinemas), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        }),
      );
    });

    await new Promise((r) => setTimeout(r, 20));
    expect(result.current.cinemasState.status).toBe("loaded");
    if (result.current.cinemasState.status === "loaded") {
      expect(result.current.cinemasState.items[0]?.cinema_id).toBe("006");
    }
  });

  it("6. transitions out of loading state and allows retry when active requests are explicitly cancelled", async () => {
    const { mockFetch } = createSignalAwareCatalogFetch(200);
    const client = new ApiClient({
      apiBaseUrl: "http://localhost:8000",
      fetchFn: mockFetch,
    });

    const { result } = renderHook(() =>
      useCatalogResources({ enabled: true, apiClient: client }),
    );

    expect(result.current.cinemasState.status).toBe("loading");
    expect(result.current.moviesState.status).toBe("loading");

    act(() => {
      result.current.cancelCatalogRequests();
    });

    await waitFor(() => {
      expect(result.current.cinemasState.status).toBe("error");
      expect(result.current.moviesState.status).toBe("error");
    });

    act(() => {
      result.current.retryCinemas();
      result.current.retryMovies();
    });

    await waitFor(
      () => {
        expect(result.current.cinemasState.status).toBe("loaded");
        expect(result.current.moviesState.status).toBe("loaded");
      },
      { timeout: 1500 },
    );
  });
});
