/**
 * Integration tests for Static Cinema Layout, 3D Seat Interaction,
 * User Seat Selection, and 2D/3D Synchronization.
 */

import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { Seatmap2D } from "../src/features/viewer/components/Seatmap2D";
import {
  StaticSeatSelectionPage,
  type SelectedScreeningContext,
} from "../src/features/viewer/components/StaticSeatSelectionPage";
import {
  getStaticCinemaLayoutById,
  resolveStaticCinemaLayout,
} from "../src/features/viewer/layout/staticCinemaLayout";
import { resolveStaticSeatColorHex } from "../src/features/viewer/seats/seatMaterials";
import {
  computeUserSeatSelectionSummary,
  toggleStaticSeatSelection,
} from "../src/features/viewer/selection/userSeatSelection";
import { createViewerStore } from "../src/features/viewer/store/viewerStore";

const SAMPLE_SCREENING: SelectedScreeningContext = {
  cinemaId: "006",
  cinemaName: "CGV Vincom Center Ba Trieu",
  cinemaAddress: "191 Ba Trieu, Ha Noi",
  movieId: "101",
  movieTitle: "Inception",
  showDate: "2026-12-12",
  showTime: "19:30",
  endTime: "22:00",
  roomName: "Cinema 1",
  formatName: "2D",
};

describe("Static Cinema Layout & 3D/2D Seat Interaction Integration", () => {
  it("resolves distinct static layouts by cinema room/format and builds valid 3D transforms", () => {
    const standard = resolveStaticCinemaLayout({
      cinemaId: "006",
      roomName: "Cinema 1",
      formatName: "2D",
    });
    expect(standard.layoutId).toBe("standard-auditorium");
    expect(standard.seats.length).toBe(280);

    const imax = resolveStaticCinemaLayout({
      cinemaId: "006",
      roomName: "IMAX Screen",
      formatName: "IMAX",
    });
    expect(imax.layoutId).toBe("imax-large");
    expect(imax.seats.length).toBe(432);

    const goldClass = resolveStaticCinemaLayout({
      cinemaId: "006",
      roomName: "Gold Class 1",
      formatName: "Gold Class",
    });
    expect(goldClass.layoutId).toBe("boutique-vip");
    expect(goldClass.seats.length).toBe(96);
  });

  it("supports multiple seat selection, deselection, and category summary in UserSeatSelection", () => {
    const layout = getStaticCinemaLayoutById("standard-auditorium");
    let selected = new Set<string>();

    const r1 = toggleStaticSeatSelection("A01", selected, layout);
    expect(r1.changed).toBe(true);
    selected = new Set(r1.nextSelectedIds);

    const r2 = toggleStaticSeatSelection("F10", selected, layout);
    expect(r2.changed).toBe(true);
    selected = new Set(r2.nextSelectedIds);

    const r3 = toggleStaticSeatSelection("M01", selected, layout);
    expect(r3.changed).toBe(true);
    selected = new Set(r3.nextSelectedIds);

    const summary = computeUserSeatSelectionSummary(selected, layout);
    expect(summary.selectedSeatCount).toBe(3);
    expect(summary.selectedLabels).toEqual(["A01", "F10", "M01"]);
    expect(summary.countsByType).toEqual({
      STANDARD: 1,
      VIP: 1,
      SWEETBOX: 1,
    });

    // Deselect F10
    const r4 = toggleStaticSeatSelection("F10", selected, layout);
    expect(r4.changed).toBe(true);
    expect(r4.nextSelectedIds.has("F10")).toBe(false);
    expect(r4.nextSelectedIds.size).toBe(2);

    // Invalid seat ID does not change selection
    const invalid = toggleStaticSeatSelection("Z99", r4.nextSelectedIds, layout);
    expect(invalid.changed).toBe(false);
  });

  it("highlights 3D seat instances dynamically on hover and selection without fake sold states", () => {
    const selected = new Set<string>(["F10"]);
    expect(resolveStaticSeatColorHex("STANDARD", "A01", selected, null)).toBe(
      "#3b82f6",
    );
    expect(resolveStaticSeatColorHex("VIP", "F10", selected, null)).toBe(
      "#10b981",
    );
    expect(
      resolveStaticSeatColorHex("SWEETBOX", "M01", selected, "M01"),
    ).toBe("#38bdf8");
    expect(resolveStaticSeatColorHex("VIP", "F11", selected, null)).toBe(
      "#f59e0b",
    );
    expect(resolveStaticSeatColorHex("SWEETBOX", "M02", selected, null)).toBe(
      "#ec4899",
    );
  });

  it("synchronizes 3D instance clicks and 2D seat clicks through ViewerStore", async () => {
    const user = userEvent.setup();
    const store = createViewerStore();

    render(<Seatmap2D store={store} />);

    // Verify no fake sold/unavailable seats exist in static seatmap
    const seatA01 = screen.getByTestId("seat-2d-A01");
    expect(seatA01).toBeEnabled();
    expect(seatA01).toHaveAttribute("aria-pressed", "false");

    // Click in 2D -> updates ViewerStore
    await user.click(seatA01);
    expect(store.isSeatSelected("A01")).toBe(true);
    expect(seatA01).toHaveAttribute("aria-pressed", "true");

    // Simulate 3D InstancedMesh click by instanceId -> updates both 3D state & 2D DOM
    const targetSeatId =
      store.getState().staticLayout.mapping.instanceIdToSeatId[25]!;
    act(() => {
      store.toggleSeatByInstanceId(25);
    });

    expect(store.isSeatSelected(targetSeatId)).toBe(true);
    expect(screen.getByTestId(`seat-2d-${targetSeatId}`)).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    expect(screen.getByTestId("summary-selected-count")).toHaveTextContent(
      "2 ghế",
    );

    // Deselect via 3D instance click
    act(() => {
      store.toggleSeatByInstanceId(25);
    });
    expect(store.isSeatSelected(targetSeatId)).toBe(false);
    expect(screen.getByTestId("summary-selected-count")).toHaveTextContent(
      "1 ghế",
    );
  });

  it("renders StaticSeatSelectionPage with priority notice, view modes, and summary counts", async () => {
    const user = userEvent.setup();
    const store = createViewerStore();
    const onBack = vi.fn();
    const onContinue = vi.fn();

    render(
      <StaticSeatSelectionPage
        screening={SAMPLE_SCREENING}
        store={store}
        webglSupportedOverride={false}
        onBackToShowtimes={onBack}
        onContinueToConfirm={onContinue}
      />,
    );

    expect(
      screen.getByTestId("static-seat-priority-notice"),
    ).toHaveTextContent(
      /Vị trí ghế bạn chọn là yêu cầu ưu tiên\. Tình trạng ghế thực tế sẽ được người cung cấp vé kiểm tra và xác nhận\./i,
    );

    const proceedBtn = screen.getByTestId("proceed-to-confirm-btn");
    expect(proceedBtn).toBeDisabled();

    // Select two seats
    await user.click(screen.getByTestId("seat-2d-A01"));
    await user.click(screen.getByTestId("seat-2d-E05"));

    expect(screen.getByTestId("selected-seats-total-count")).toHaveTextContent(
      "2",
    );
    expect(proceedBtn).toBeEnabled();

    await user.click(proceedBtn);
    expect(onContinue).toHaveBeenCalledTimes(1);
  });
});
