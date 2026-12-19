import { describe, expect, it } from "vitest";
import { buildStaticCinemaLayoutFromDto } from "../src/features/viewer/api/roomLayoutsApi";
import {
  SAMPLE_CINEMAS_RESPONSE,
  SAMPLE_MOVIES_RESPONSE,
  SAMPLE_ROOM_LAYOUT_RESOLVE_RESPONSE,
  SAMPLE_ROOM_LAYOUTS_RESPONSE,
  SAMPLE_SHOWTIMES_RESPONSE,
} from "./fixtures/backendFixtures";

describe("Backend DTO Compatibility & Static Layout Contracts", () => {
  it("verifies Catalog and Showtime fixtures match backend DTO contracts", () => {
    expect(SAMPLE_CINEMAS_RESPONSE.data.items[0]?.cinema_id).toBe("006");
    expect(SAMPLE_MOVIES_RESPONSE.data.items[0]?.sku).toBe("MOV_101");
    expect(SAMPLE_SHOWTIMES_RESPONSE.data.items[0]?.room_name).toBe("Cinema 1");
  });

  it("transforms StaticRoomLayoutDto into a valid StaticCinemaLayout without availability fields", () => {
    const dto = SAMPLE_ROOM_LAYOUTS_RESPONSE.data.items[0]!;
    expect(dto.is_static_layout).toBe(true);
    expect(SAMPLE_ROOM_LAYOUT_RESOLVE_RESPONSE.data.matched_rule).toBe(
      "DEFAULT_STANDARD",
    );

    const layout = buildStaticCinemaLayoutFromDto(dto);
    expect(layout.layoutId).toBe("standard-auditorium");
    expect(layout.seats.length).toBe(280);
    expect(layout.rows.length).toBe(14);

    // Ensure StaticSeat contains physical & category attributes only (no live availability status)
    const firstSeat = layout.seats[0]!;
    expect(firstSeat.seatId).toBe("A01");
    expect(firstSeat.seatType).toBe("STANDARD");
    expect("availabilityStatus" in firstSeat).toBe(false);
    expect("sellingPrice" in firstSeat).toBe(false);
  });
});
