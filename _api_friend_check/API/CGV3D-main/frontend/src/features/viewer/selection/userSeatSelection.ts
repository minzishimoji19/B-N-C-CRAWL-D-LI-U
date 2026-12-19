/**
 * User Seat Selection Domain (`userSeatSelection.ts`).
 *
 * Purely manages the customer's chosen seat preferences in frontend memory
 * (`selectedSeatIds`, `hoveredSeatId`, and derived summary counts).
 *
 * Strictly decoupled from `StaticCinemaLayout` physical structure and never
 * models live CGV seat reservations or sold/held states.
 */

import type {
  StaticCinemaLayout,
  StaticSeat,
  StaticSeatCategory,
} from "../layout/staticCinemaLayout";

export interface UserSeatTypeCounts {
  readonly STANDARD: number;
  readonly VIP: number;
  readonly SWEETBOX: number;
}

export interface UserSeatSelectionSummary {
  readonly selectedSeats: readonly StaticSeat[];
  readonly selectedSeatCount: number;
  readonly selectedLabels: readonly string[];
  readonly countsByType: UserSeatTypeCounts;
}

export const SEAT_CATEGORY_LABELS: Readonly<
  Record<StaticSeatCategory, string>
> = {
  STANDARD: "Standard",
  VIP: "VIP",
  SWEETBOX: "Sweetbox",
} as const;

export function toggleStaticSeatSelection(
  seatId: string,
  currentSelectedIds: ReadonlySet<string>,
  layout: StaticCinemaLayout,
): {
  readonly changed: boolean;
  readonly nextSelectedIds: ReadonlySet<string>;
} {
  const cleanId = seatId.trim();
  if (!cleanId || !layout.mapping.seatsById.has(cleanId)) {
    return {
      changed: false,
      nextSelectedIds: currentSelectedIds,
    };
  }

  const next = new Set<string>(currentSelectedIds);
  if (next.has(cleanId)) {
    next.delete(cleanId);
  } else {
    next.add(cleanId);
  }

  return {
    changed: true,
    nextSelectedIds: next,
  };
}

export function computeUserSeatSelectionSummary(
  selectedSeatIds: ReadonlySet<string>,
  layout: StaticCinemaLayout,
): UserSeatSelectionSummary {
  const matched: StaticSeat[] = [];
  let standardCount = 0;
  let vipCount = 0;
  let sweetboxCount = 0;

  for (const id of selectedSeatIds) {
    const seat = layout.mapping.seatsById.get(id);
    if (!seat) {
      continue;
    }
    matched.push(seat);
    if (seat.seatType === "VIP") {
      vipCount += 1;
    } else if (seat.seatType === "SWEETBOX") {
      sweetboxCount += 1;
    } else {
      standardCount += 1;
    }
  }

  matched.sort((a, b) => {
    if (a.rowIndex !== b.rowIndex) {
      return a.rowIndex - b.rowIndex;
    }
    return a.seatNumber - b.seatNumber;
  });

  return {
    selectedSeats: matched,
    selectedSeatCount: matched.length,
    selectedLabels: matched.map((s) => s.displayLabel),
    countsByType: {
      STANDARD: standardCount,
      VIP: vipCount,
      SWEETBOX: sweetboxCount,
    },
  };
}

export function formatSelectedSeatsDisplay(
  summary: UserSeatSelectionSummary,
): string {
  if (summary.selectedSeats.length === 0) {
    return "Chưa chọn ghế";
  }
  return summary.selectedSeats
    .map((seat) => `${seat.displayLabel} (${SEAT_CATEGORY_LABELS[seat.seatType]})`)
    .join(", ");
}
