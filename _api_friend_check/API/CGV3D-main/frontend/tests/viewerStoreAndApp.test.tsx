import { render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { App } from "../src/app/App";
import {
  formatRouteToPathname,
  parseRouteFromPathname,
} from "../src/app/router";
import { createViewerStore } from "../src/features/viewer/store/viewerStore";
import { ApiClient } from "../src/lib/api/apiClient";
import {
  SAMPLE_CINEMAS_RESPONSE,
  SAMPLE_MOVIES_RESPONSE,
} from "./fixtures/backendFixtures";

describe("ViewerStore & Static 3D Application Shell", () => {
  it("manages StaticCinemaLayout and UserSeatSelection cleanly in memory without snapshot state", () => {
    const store = createViewerStore();
    const initial = store.getState();

    expect(initial.viewerMode).toBe("STATIC_LAYOUT");
    expect(initial.staticLayout.layoutId).toBe("standard-auditorium");
    expect(initial.staticLayout.seats.length).toBe(280);
    expect(initial.selectedSeatIds.size).toBe(0);

    // Select multiple seats (Standard A01 and VIP F08)
    expect(store.toggleSeat("A01")).toBe(true);
    expect(store.toggleSeat("F08")).toBe(true);
    expect(store.toggleSeat("M01")).toBe(true);

    const s1 = store.getState();
    expect(s1.selectedSeatIds.size).toBe(3);
    expect(s1.selectionSummary.selectedLabels).toEqual(["A01", "F08", "M01"]);
    expect(s1.selectionSummary.countsByType).toEqual({
      STANDARD: 1,
      VIP: 1,
      SWEETBOX: 1,
    });

    // Deselect one seat
    expect(store.toggleSeat("F08")).toBe(true);
    expect(store.getState().selectedSeatIds.has("F08")).toBe(false);
    expect(store.getState().selectedSeatIds.size).toBe(2);

    // Resolve IMAX room layout dynamically by format without network requests
    const resolved = store.configureRoomForShowtime({
      cinemaId: "006",
      roomName: "IMAX Laser",
      formatName: "IMAX",
    });
    expect(resolved.layoutId).toBe("imax-large");
    expect(store.getState().staticLayout.seats.length).toBe(432);
    expect(store.getState().selectedSeatIds.size).toBe(0);

    // Clear selection
    store.toggleSeat("B05");
    store.clearSelection();
    expect(store.getState().selectedSeatIds.size).toBe(0);
  });

  it("parses and formats customer journey routes cleanly", () => {
    expect(parseRouteFromPathname("/")).toEqual({ name: "cinemas" });
    expect(parseRouteFromPathname("/movies", "?cinemaId=006")).toEqual({
      name: "movies",
      cinemaId: "006",
    });
    expect(
      parseRouteFromPathname(
        "/showtimes",
        "?cinemaId=006&movieId=101&date=2026-11-24",
      ),
    ).toEqual({
      name: "showtimes",
      cinemaId: "006",
      movieId: "101",
      date: "2026-11-24",
    });
    expect(parseRouteFromPathname("/seats")).toEqual({ name: "seats" });
    expect(parseRouteFromPathname("/confirm")).toEqual({ name: "confirm" });
    expect(parseRouteFromPathname("/debug/viewer")).toEqual({
      name: "placeholder-viewer",
    });

    expect(formatRouteToPathname({ name: "cinemas" })).toBe("/");
    expect(formatRouteToPathname({ name: "movies", cinemaId: "006" })).toBe(
      "/movies?cinemaId=006",
    );
    expect(formatRouteToPathname({ name: "seats" })).toBe("/seats");
    expect(formatRouteToPathname({ name: "confirm" })).toBe("/confirm");
  });

  it("renders application shell, loads cinemas, and renders independent assistance disclaimer", async () => {
    const store = createViewerStore();
    const mockFetch = vi.fn<typeof fetch>().mockImplementation(async (input) => {
      const url = String(input);
      if (url.includes("/api/v1/cinemas")) {
        return new Response(JSON.stringify(SAMPLE_CINEMAS_RESPONSE), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        });
      }
      if (url.includes("/api/v1/movies")) {
        return new Response(JSON.stringify(SAMPLE_MOVIES_RESPONSE), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        });
      }
      return new Response("Not Found", { status: 404 });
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

    expect(
      screen.getByRole("button", { name: "CGV3D — Khám phá phim" }),
    ).toBeInTheDocument();
    expect(
      screen.getByText(/không giữ chỗ hay xác nhận đặt vé tự động/i),
    ).toBeInTheDocument();

    await waitFor(() => {
      expect(
        screen.getByText("CGV Vincom Center Ba Trieu"),
      ).toBeInTheDocument();
    });
  });

  it("displays structured catalog API error state when backend returns an error envelope", async () => {
    const store = createViewerStore();
    const mockFetch = vi.fn<typeof fetch>().mockResolvedValue(
      new Response(
        JSON.stringify({
          error: {
            code: "CGV_UPSTREAM_UNAVAILABLE",
            message: "Upstream CGV catalog service is temporarily unreachable.",
          },
          meta: {
            request_id: "req-err-503",
          },
        }),
        {
          status: 503,
          headers: { "Content-Type": "application/json" },
        },
      ),
    );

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
      const errorBox = screen.getByTestId("cinemas-error");
      expect(errorBox).toHaveTextContent(/CGV_UPSTREAM_UNAVAILABLE/i);
      expect(errorBox).toHaveTextContent(/req-err-503/i);
    });
  });
});
