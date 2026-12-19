/**
 * End-to-End Customer Journey & Zalo Integration Tests:
 * 1. Cinema selection (Step 1)
 * 2. Movie selection (Step 2)
 * 3. Showtime selection & stale response protection (Step 3)
 * 4. 3D Cinema & static seat selection / deselection / multiple seats (Step 4)
 * 5. Booking confirmation summary & editing back (Step 5)
 * 6. Direct Zalo contact URL generation, message encoding, and missing config fallback (Step 6)
 * 7. Strictly zero real-time seatmap or snapshot API calls across the entire journey.
 */

import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "../src/app/App";
import { createViewerStore } from "../src/features/viewer/store/viewerStore";
import {
  buildZaloContactLink,
  formatZaloBookingMessage,
  getZaloContactConfig,
  type ZaloContactConfig,
} from "../src/features/zalo/config/zaloConfig";
import { ApiClient } from "../src/lib/api/apiClient";
import {
  SAMPLE_CINEMAS_RESPONSE,
  SAMPLE_MOVIES_RESPONSE,
  SAMPLE_SHOWTIMES_RESPONSE,
} from "./fixtures/backendFixtures";

function jsonResponse(body: unknown, status: number = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

const VALID_ZALO_CONFIG: ZaloContactConfig = getZaloContactConfig({
  contactUrl: "https://zalo.me/0901234567",
  zaloId: "0901234567",
  displayName: "VeXemPhim3D",
  ctaText: "LIÊN HỆ ĐẶT VÉ QUA ZALO",
  messageQueryParam: "text",
});

const UNCONFIGURED_ZALO_CONFIG: ZaloContactConfig = getZaloContactConfig({
  contactUrl: "https://zalo.me/YOUR_ZALO_PHONE_OR_ID",
  zaloId: "YOUR_ZALO_PHONE_OR_ID",
  displayName: "VeXemPhim3D",
  ctaText: "LIÊN HỆ ĐẶT VÉ QUA ZALO",
  messageQueryParam: "text",
});

describe("Customer Journey & Direct Zalo Contact Integration", () => {
  beforeEach(() => {
    window.history.replaceState(null, "", "/");
  });

  it("formats Zalo booking message and encodes URL parameters properly", () => {
    const store = createViewerStore();
    const layout = store.getState().staticLayout;
    const seatA01 = layout.mapping.seatsById.get("A01")!;
    const seatF08 = layout.mapping.seatsById.get("F08")!;

    const msg = formatZaloBookingMessage({
      cinemaName: "CGV Vincom Center Bà Triệu",
      movieTitle: "Đào, Phở và Piano",
      showDate: "2026-12-12",
      showTime: "19:30 - 21:45",
      roomName: "Cinema 1",
      selectedSeats: [seatA01, seatF08],
    });

    expect(msg).toContain("Rạp: CGV Vincom Center Bà Triệu");
    expect(msg).toContain("Phim: Đào, Phở và Piano");
    expect(msg).toContain("Ngày chiếu: 2026-12-12");
    expect(msg).toContain("Giờ chiếu: 19:30 - 21:45");
    expect(msg).toContain("Phòng: Cinema 1");
    expect(msg).toContain("Ghế mong muốn: A01 (Standard), F08 (VIP)");

    const built = buildZaloContactLink(VALID_ZALO_CONFIG, {
      cinemaName: "CGV Vincom Center Bà Triệu",
      movieTitle: "Đào, Phở và Piano",
      showDate: "2026-12-12",
      showTime: "19:30",
      roomName: "Cinema 1",
      selectedSeats: [seatA01, seatF08],
    });

    expect(built.isConfigured).toBe(true);
    expect(built.href).toBe(
      `https://zalo.me/0901234567?text=${encodeURIComponent(built.message)}`,
    );
    expect(built.encodedMessage).toBe(encodeURIComponent(built.message));
  });

  it("supports custom {{message}} template in Zalo deep links and handles missing Zalo config gracefully", () => {
    const customTemplateConfig = getZaloContactConfig({
      contactUrl: "https://zalo.me/oa12345?msg={{message}}",
      zaloId: "oa12345",
    });

    const builtCustom = buildZaloContactLink(customTemplateConfig, {
      cinemaName: "CGV Test",
      movieTitle: "Inception",
      showDate: "2026-12-12",
      showTime: "20:00",
      roomName: "IMAX",
      selectedSeats: [],
    });

    expect(builtCustom.isConfigured).toBe(true);
    expect(builtCustom.href).toContain("https://zalo.me/oa12345?msg=");
    expect(builtCustom.href).not.toContain("{{message}}");

    expect(UNCONFIGURED_ZALO_CONFIG.isConfigured).toBe(false);
    expect(UNCONFIGURED_ZALO_CONFIG.configurationNotice).toBeTruthy();

    const builtUnconfigured = buildZaloContactLink(UNCONFIGURED_ZALO_CONFIG, {
      cinemaName: "CGV Test",
      movieTitle: "Inception",
      showDate: "2026-12-12",
      showTime: "20:00",
      roomName: "IMAX",
      selectedSeats: [],
    });

    expect(builtUnconfigured.isConfigured).toBe(false);
    expect(builtUnconfigured.href).toBeNull();
    expect(builtUnconfigured.message).toContain("Rạp: CGV Test");
  });

  it("executes full 6-step customer flow (Cinema -> Movie -> Showtime -> 3D/2D Seats -> Confirmation -> Zalo) with ZERO seatmap/snapshot calls", async () => {
    const user = userEvent.setup();
    const store = createViewerStore();
    const openExternalSpy = vi.fn().mockReturnValue(true);

    const mockFetch = vi.fn<typeof fetch>().mockImplementation(async (input) => {
      const url = String(input);
      if (url.includes("/api/v1/cinemas")) {
        return jsonResponse(SAMPLE_CINEMAS_RESPONSE);
      }
      if (url.includes("/api/v1/movies")) {
        return jsonResponse(SAMPLE_MOVIES_RESPONSE);
      }
      if (url.includes("/api/v1/showtimes/by-cinema/006")) {
        return jsonResponse(SAMPLE_SHOWTIMES_RESPONSE);
      }
      return jsonResponse({}, 404);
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
        zaloConfigOverride={VALID_ZALO_CONFIG}
        openExternalUrl={openExternalSpy}
      />,
    );

    // STEP 1: Cinema Selection
    await waitFor(() => {
      expect(screen.getByTestId("cinema-card-006")).toBeInTheDocument();
    });
    const continueToMoviesBtn = screen.getByTestId("continue-to-movies-btn");
    expect(continueToMoviesBtn).toBeDisabled();

    await user.click(screen.getByTestId("cinema-card-006"));
    expect(screen.getByTestId("selected-cinema-summary")).toHaveTextContent(
      "CGV Vincom Center Ba Trieu",
    );
    expect(continueToMoviesBtn).toBeEnabled();
    await user.click(continueToMoviesBtn);

    // STEP 2: Movie Selection
    await waitFor(() => {
      expect(screen.getByTestId("movie-card-101")).toBeInTheDocument();
    });
    expect(screen.getByTestId("movie-step-cinema-summary")).toHaveTextContent(
      "CGV Vincom Center Ba Trieu",
    );

    const continueToShowtimesBtn = screen.getByTestId(
      "continue-to-showtimes-btn",
    );
    expect(continueToShowtimesBtn).toBeDisabled();

    await user.click(screen.getByTestId("movie-card-101"));
    expect(continueToShowtimesBtn).toBeEnabled();
    await user.click(continueToShowtimesBtn);

    // STEP 3: Showtime Selection (No real-time seatmap requests!)
    await waitFor(() => {
      expect(screen.getByTestId("showtime-card-3001")).toBeInTheDocument();
    });
    const proceedToSeatsBtn = screen.getByTestId("proceed-to-seats-btn");
    expect(proceedToSeatsBtn).toBeDisabled();

    await user.click(screen.getByTestId("showtime-card-3001"));
    expect(proceedToSeatsBtn).toBeEnabled();
    await user.click(proceedToSeatsBtn);

    // STEP 4: 3D Cinema & Static Seat Selection
    await waitFor(() => {
      expect(
        screen.getByTestId("static-seat-selection-page"),
      ).toBeInTheDocument();
    });
    expect(window.location.pathname).toBe("/seats");

    await user.click(screen.getByTestId("seat-2d-A01"));
    await user.click(screen.getByTestId("seat-2d-F08"));
    await user.click(screen.getByTestId("seat-2d-M01"));
    expect(screen.getByTestId("selected-seats-total-count")).toHaveTextContent(
      "3",
    );

    // Deselect M01
    await user.click(screen.getByTestId("seat-2d-M01"));
    expect(screen.getByTestId("selected-seats-total-count")).toHaveTextContent(
      "2",
    );

    await user.click(screen.getByTestId("proceed-to-confirm-btn"));

    // STEP 5: Booking Confirmation
    await waitFor(() => {
      expect(
        screen.getByTestId("booking-confirmation-page"),
      ).toBeInTheDocument();
    });
    expect(window.location.pathname).toBe("/confirm");
    expect(screen.getByTestId("confirm-cinema-name")).toHaveTextContent(
      "CGV Vincom Center Ba Trieu",
    );
    expect(screen.getByTestId("confirm-movie-title")).toHaveTextContent(
      "Inception",
    );
    expect(screen.getByTestId("confirm-show-date")).toHaveTextContent(
      "2026-11-23",
    );
    expect(screen.getByTestId("confirm-show-time")).toHaveTextContent(
      "19:30 – 22:00",
    );
    expect(screen.getByTestId("confirm-room-name")).toHaveTextContent(
      "Cinema 1",
    );
    expect(screen.getByTestId("confirm-selected-seats")).toHaveTextContent(
      "A01 (Standard)",
    );
    expect(screen.getByTestId("confirm-selected-seats")).toHaveTextContent(
      "F08 (VIP)",
    );

    // Allow going back to edit seats without losing cinema/movie/showtime context
    await user.click(screen.getByTestId("back-to-edit-seats-btn"));
    expect(
      screen.getByTestId("static-seat-selection-page"),
    ).toBeInTheDocument();
    await user.click(screen.getByTestId("seat-2d-F09"));
    await user.click(screen.getByTestId("proceed-to-confirm-btn"));

    // STEP 6: Direct Zalo Contact
    const preview = screen.getByTestId(
      "zalo-message-preview",
    ) as HTMLTextAreaElement;
    expect(preview.value).toContain("Rạp: CGV Vincom Center Ba Trieu");
    expect(preview.value).toContain("Phim: Inception");
    expect(preview.value).toContain("Ngày chiếu: 2026-11-23");
    expect(preview.value).toContain("Giờ chiếu: 19:30 - 22:00");
    expect(preview.value).toContain("Phòng: Cinema 1");
    expect(preview.value).toContain("A01 (Standard), F08 (VIP), F09 (VIP)");

    const zaloBtn = screen.getByTestId("zalo-contact-cta");
    expect(zaloBtn).toHaveTextContent("LIÊN HỆ ĐẶT VÉ QUA ZALO");
    expect(zaloBtn).toBeEnabled();

    await user.click(zaloBtn);
    expect(openExternalSpy).toHaveBeenCalledTimes(1);
    const openedUrl = String(openExternalSpy.mock.calls[0]?.[0]);
    expect(openedUrl.startsWith("https://zalo.me/0901234567?text=")).toBe(true);
    expect(screen.getByTestId("zalo-fallback-panel")).toBeInTheDocument();

    // Assert ZERO real-time seatmap, snapshot, quote, or DB booking requests were made
    const calledUrls = mockFetch.mock.calls.map((c) => String(c[0]));
    expect(calledUrls.some((u) => u.includes("seatmap"))).toBe(false);
    expect(calledUrls.some((u) => u.includes("snapshot"))).toBe(false);
    expect(calledUrls.some((u) => u.includes("quotes"))).toBe(false);
    expect(calledUrls.some((u) => u.includes("booking-requests"))).toBe(false);
  });

  it("shows fallback copy guidance and disables Zalo button when Zalo config is missing", async () => {
    const store = createViewerStore();
    store.toggleSeat("A01");

    render(
      <App
        initialRoute={{ name: "confirm" }}
        initialScreening={{
          cinemaId: "006",
          cinemaName: "CGV Vincom Center Ba Trieu",
          movieTitle: "Inception",
          showDate: "2026-12-12",
          showTime: "19:30",
          roomName: "Cinema 1",
        }}
        store={store}
        webglSupportedOverride={false}
        zaloConfigOverride={UNCONFIGURED_ZALO_CONFIG}
      />,
    );

    expect(screen.getByTestId("zalo-unconfigured-warning")).toBeInTheDocument();
    expect(screen.getByTestId("zalo-contact-cta")).toBeDisabled();
    expect(screen.getByTestId("zalo-fallback-panel")).toBeInTheDocument();
  });

  it("prevents stale earlier showtime responses from overwriting newer date selections", async () => {
    const store = createViewerStore();
    let resolveSlowDate1: ((res: Response) => void) | null = null;

    const date1Payload = {
      data: {
        total: 1,
        query_date: "2026-11-23",
        items: [
          {
            ...SAMPLE_SHOWTIMES_RESPONSE.data.items[0]!,
            session_id: "STALE_SESSION_9001",
            start_time: "10:00",
          },
        ],
      },
      meta: { request_id: "req-stale" },
    };

    const date2Payload = {
      data: {
        total: 1,
        query_date: "2026-11-24",
        items: [
          {
            ...SAMPLE_SHOWTIMES_RESPONSE.data.items[0]!,
            session_id: "FRESH_SESSION_9002",
            show_date: "2026-11-24",
            start_time: "20:15",
          },
        ],
      },
      meta: { request_id: "req-fresh" },
    };

    const mockFetch = vi.fn<typeof fetch>().mockImplementation((input) => {
      const url = String(input);
      if (url.includes("/api/v1/cinemas")) {
        return Promise.resolve(jsonResponse(SAMPLE_CINEMAS_RESPONSE));
      }
      if (url.includes("/api/v1/movies")) {
        return Promise.resolve(jsonResponse(SAMPLE_MOVIES_RESPONSE));
      }
      if (url.includes("date=2026-11-23")) {
        return new Promise<Response>((resolve) => {
          resolveSlowDate1 = resolve;
        });
      }
      if (url.includes("date=2026-11-24")) {
        return Promise.resolve(jsonResponse(date2Payload));
      }
      return Promise.resolve(jsonResponse({}, 404));
    });

    const client = new ApiClient({
      apiBaseUrl: "http://localhost:8000",
      fetchFn: mockFetch,
    });

    render(
      <App
        initialRoute={{
          name: "showtimes",
          cinemaId: "006",
          movieId: "101",
          date: "2026-11-23",
        }}
        apiClient={client}
        store={store}
        webglSupportedOverride={false}
      />,
    );

    fireEvent.change(screen.getByTestId("showtime-date-input"), {
      target: { value: "2026-11-24" },
    });

    await waitFor(() => {
      expect(
        screen.getByTestId("showtime-card-FRESH_SESSION_9002"),
      ).toBeInTheDocument();
    });

    resolveSlowDate1!(jsonResponse(date1Payload));
    await new Promise((r) => setTimeout(r, 30));

    expect(
      screen.queryByTestId("showtime-card-STALE_SESSION_9001"),
    ).not.toBeInTheDocument();
    expect(
      screen.getByTestId("showtime-card-FRESH_SESSION_9002"),
    ).toBeInTheDocument();
  });
});
