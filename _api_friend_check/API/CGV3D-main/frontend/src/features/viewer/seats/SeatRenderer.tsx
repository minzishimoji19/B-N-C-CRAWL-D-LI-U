/**
 * Top-level seat rendering layer mounted inside `RoomSceneRoot` (`SeatRenderer.tsx`).
 *
 * - In `STATIC_LAYOUT` mode (default customer flow), mounts `StaticSeatInstanceBatch`
 *   rendering physical seats from `StaticCinemaLayout` highlighted by `UserSeatSelection`.
 * - In `GRAYBOX_SANDBOX` mode (engineering engine benchmark), mounts `SeatInstanceBatch`.
 */

import React, { useMemo } from "react";
import { useViewerStore } from "../hooks/useViewerStore";
import { viewerStore, type ViewerStore } from "../store/viewerStore";
import { SeatInstanceBatch } from "./SeatInstanceBatch";
import { StaticSeatInstanceBatch } from "./StaticSeatInstanceBatch";

export interface SeatRendererProps {
  readonly store?: ViewerStore;
}

export function SeatRenderer({
  store = viewerStore,
}: SeatRendererProps): React.JSX.Element | null {
  const viewerMode = useViewerStore((s) => s.viewerMode, store);
  const staticLayout = useViewerStore((s) => s.staticLayout, store);
  const selectedSeatIds = useViewerStore((s) => s.selectedSeatIds, store);
  const hoveredSeatId = useViewerStore((s) => s.hoveredSeatId, store);

  const grayboxFixture = useViewerStore((s) => s.grayboxFixture, store);
  const hoveredSyntheticSeatId = useViewerStore(
    (s) => s.hoveredSyntheticSeatId,
    store,
  );
  const selectedSyntheticSeatIds = useViewerStore(
    (s) => s.selectedSyntheticSeatIds,
    store,
  );

  const categoryLayouts = useMemo(() => (["STANDARD", "VIP", "SWEETBOX"] as const).map(category => {
    const seats = staticLayout.seats.filter(seat => seat.seatType === category);
    return { ...staticLayout, layoutId: `${staticLayout.layoutId}-${category}`, seats,
      mapping: { instanceIdToSeatId: seats.map(seat => seat.seatId), seatIdToInstanceId: new Map(seats.map((seat, index) => [seat.seatId, index])), seatsById: new Map(seats.map(seat => [seat.seatId, seat])) } };
  }), [staticLayout]);

  if (viewerMode === "GRAYBOX_SANDBOX") {
    return (
      <SeatInstanceBatch
        config={grayboxFixture.config}
        seats={grayboxFixture.seats}
        mapping={grayboxFixture.mapping}
        hoveredSeatId={hoveredSyntheticSeatId}
        selectedSeatIds={selectedSyntheticSeatIds}
        onHoverSeat={(id) => store.setHoveredSyntheticSeat(id)}
        onToggleSeat={(id) => store.toggleSyntheticSeat(id)}
      />
    );
  }

  return (
    <>{categoryLayouts.map(layout => <StaticSeatInstanceBatch
      key={layout.layoutId}
      layout={layout}
      selectedSeatIds={selectedSeatIds}
      hoveredSeatId={hoveredSeatId}
      onHoverSeat={(id) => store.setHoveredSeat(id)}
      onToggleSeat={(id) => store.toggleSeat(id)}
    />)}</>
  );
}
