/**
 * Static Cinema Layout Domain (`staticCinemaLayout.ts`).
 *
 * Strictly models physical auditorium geometry, row hierarchy, 3D transforms,
 * and seat categories (`STANDARD`, `VIP`, `SWEETBOX`).
 *
 * CRITICAL INVARIANTS:
 * - Contains NO real-time seat availability (`SOLD`, `HELD`, `UNAVAILABLE`).
 * - Contains NO snapshot IDs or live CGV polling metadata.
 * - Contains NO User Seat Selection state (managed separately in `userSeatSelection.ts`).
 */

import type { AuditoriumBounds } from "../camera/cameraTypes";
import { toThreeTransform } from "../domain/coordinateSystem";
import { computeGrayboxAuditoriumBounds } from "../fixtures/grayboxRoomFixture";
import {
  computeSeatColumnX,
  formatRowLabel,
} from "../seats/seatLayoutGenerator";
import type {
  GrayboxRoomConfig,
  SyntheticSeatSection,
} from "../seats/seatTypes";
import type { QuaternionDto, Vec3Dto } from "../types/viewer.dto";

export type StaticSeatCategory = "STANDARD" | "VIP" | "SWEETBOX";

export interface StaticRowTierRule {
  readonly fromRowIndex: number;
  readonly toRowIndex: number;
  readonly seatType: StaticSeatCategory;
}

export interface StaticSeat {
  /** Deterministic human-readable seat identifier within the room (e.g. "A01", "F12") */
  readonly seatId: string;
  readonly displayLabel: string;
  /** 0-based row index from front screen (0) to rear wall (rowCount - 1) */
  readonly rowIndex: number;
  /** Row letter ("A", "B", ...) */
  readonly rowLabel: string;
  /** 0-based column index within row */
  readonly seatIndexInRow: number;
  /** 1-based seat number within row */
  readonly seatNumber: number;
  readonly section: SyntheticSeatSection;
  readonly seatType: StaticSeatCategory;
  /** Visual couple-seat group label for adjacent Sweetbox seats (e.g. "M01-M02"), or null */
  readonly coupleGroup: string | null;
  /** Physical 3D anchor position in MODEL_LOCAL meters (+Y up, -Z forward toward screen) */
  readonly position: Vec3Dto;
  /** Physical 3D orientation quaternion (XYZW) in MODEL_LOCAL space */
  readonly rotation: QuaternionDto;
}

export type StaticLayoutGridPosition =
  | {
      readonly kind: "AISLE_GAP";
      readonly key: string;
    }
  | {
      readonly kind: "SEAT";
      readonly seat: StaticSeat;
    };

export interface StaticLayoutRow {
  readonly rowIndex: number;
  readonly rowLabel: string;
  readonly seatType: StaticSeatCategory;
  readonly positions: readonly StaticLayoutGridPosition[];
}

export interface StaticSeatInstanceMapping {
  readonly instanceIdToSeatId: readonly string[];
  readonly seatIdToInstanceId: ReadonlyMap<string, number>;
  readonly seatsById: ReadonlyMap<string, StaticSeat>;
}

export interface StaticCinemaLayoutSpec {
  readonly layoutId: string;
  readonly layoutName: string;
  readonly description: string;
  readonly config: GrayboxRoomConfig;
  readonly rowTiers: readonly StaticRowTierRule[];
}

export interface StaticCinemaLayout {
  readonly layoutId: string;
  readonly layoutName: string;
  readonly description: string;
  readonly config: GrayboxRoomConfig;
  readonly bounds: AuditoriumBounds;
  readonly screenDimensions: {
    readonly width: number;
    readonly height: number;
    readonly frameThickness: number;
    readonly stageHeight: number;
    readonly stageDepth: number;
  };
  readonly seats: readonly StaticSeat[];
  readonly rows: readonly StaticLayoutRow[];
  readonly mapping: StaticSeatInstanceMapping;
}

export const STATIC_CINEMA_LAYOUT_SPECS: readonly StaticCinemaLayoutSpec[] = [
  {
    layoutId: "standard-auditorium",
    layoutName: "Phòng Chiếu Tiêu Chuẩn (Standard 2D/3D)",
    description:
      "Cấu trúc phòng chiếu bậc thang 14 hàng × 20 ghế gồm khu vực Standard, VIP trung tâm và hàng đôi Sweetbox cuối phòng.",
    config: {
      rowCount: 14,
      seatsPerRow: 20,
      seatSpacing: 0.62,
      rowSpacing: 1.05,
      aisleWidth: 1.3,
      sideAisleWidth: 1.2,
      seatWidth: 0.52,
      seatDepth: 0.56,
      seatHeight: 0.88,
      firstRowZ: -7.5,
      firstRowElevationY: 0.25,
      rowElevationStepY: 0.26,
    },
    rowTiers: [
      { fromRowIndex: 0, toRowIndex: 3, seatType: "STANDARD" },
      { fromRowIndex: 4, toRowIndex: 11, seatType: "VIP" },
      { fromRowIndex: 12, toRowIndex: 13, seatType: "SWEETBOX" },
    ],
  },
  {
    layoutId: "imax-large",
    layoutName: "Phòng Chiếu Lớn (IMAX / Starium)",
    description:
      "Cấu trúc phòng chiếu màn hình cực đại 18 hàng × 24 ghế với tầm nhìn bao quát.",
    config: {
      rowCount: 18,
      seatsPerRow: 24,
      seatSpacing: 0.62,
      rowSpacing: 1.05,
      aisleWidth: 1.35,
      sideAisleWidth: 1.2,
      seatWidth: 0.52,
      seatDepth: 0.56,
      seatHeight: 0.88,
      firstRowZ: -8.5,
      firstRowElevationY: 0.25,
      rowElevationStepY: 0.26,
    },
    rowTiers: [
      { fromRowIndex: 0, toRowIndex: 4, seatType: "STANDARD" },
      { fromRowIndex: 5, toRowIndex: 15, seatType: "VIP" },
      { fromRowIndex: 16, toRowIndex: 17, seatType: "SWEETBOX" },
    ],
  },
  {
    layoutId: "boutique-vip",
    layoutName: "Phòng Chiếu Đặc Biệt (Gold Class / L'amour)",
    description:
      "Cấu trúc phòng chiếu cao cấp 8 hàng × 12 ghế khoảng cách rộng rãi.",
    config: {
      rowCount: 8,
      seatsPerRow: 12,
      seatSpacing: 0.82,
      rowSpacing: 1.35,
      aisleWidth: 1.4,
      sideAisleWidth: 1.3,
      seatWidth: 0.64,
      seatDepth: 0.66,
      seatHeight: 0.92,
      firstRowZ: -6.2,
      firstRowElevationY: 0.25,
      rowElevationStepY: 0.28,
    },
    rowTiers: [
      { fromRowIndex: 0, toRowIndex: 5, seatType: "VIP" },
      { fromRowIndex: 6, toRowIndex: 7, seatType: "SWEETBOX" },
    ],
  },
] as const;

/**
 * Optional cinema + room label overrides: key format `${cinemaId}::${ROOM_NAME_UPPER}` -> `layoutId`.
 * Add entries here to bind a specific cinema's room label to a custom layout ID.
 */
export const CINEMA_ROOM_STATIC_OVERRIDES: Readonly<Record<string, string>> = {};

function resolveRowSeatCategory(
  rowIndex: number,
  tiers: readonly StaticRowTierRule[],
): StaticSeatCategory {
  for (const tier of tiers) {
    if (rowIndex >= tier.fromRowIndex && rowIndex <= tier.toRowIndex) {
      return tier.seatType;
    }
  }
  return "STANDARD";
}

export function buildStaticCinemaLayout(
  spec: StaticCinemaLayoutSpec,
): StaticCinemaLayout {
  const { config } = spec;
  if (config.rowCount <= 0 || config.seatsPerRow <= 0) {
    throw new Error("rowCount and seatsPerRow must be positive integers.");
  }

  const seats: StaticSeat[] = [];
  const rows: StaticLayoutRow[] = [];
  const instanceIdToSeatId: string[] = [];
  const seatIdToInstanceId = new Map<string, number>();
  const seatsById = new Map<string, StaticSeat>();

  const forwardRotation = { x: 0, y: 0, z: 0, w: 1 } as const;

  for (let r = 0; r < config.rowCount; r += 1) {
    const rowLabel = formatRowLabel(r);
    const rowSeatType = resolveRowSeatCategory(r, spec.rowTiers);
    const z = Number((config.firstRowZ + r * config.rowSpacing).toFixed(4));
    const y = Number(
      (config.firstRowElevationY + r * config.rowElevationStepY).toFixed(4),
    );

    const rowPositions: StaticLayoutGridPosition[] = [];
    let previousSection: SyntheticSeatSection | null = null;

    for (let s = 0; s < config.seatsPerRow; s += 1) {
      const seatNumber = s + 1;
      const paddedSeat = String(seatNumber).padStart(2, "0");
      const seatId = `${rowLabel}${paddedSeat}`;
      const { x, section } = computeSeatColumnX(s, config);

      if (previousSection !== null && previousSection !== section) {
        rowPositions.push({
          kind: "AISLE_GAP",
          key: `aisle-${rowLabel}-${previousSection}-${section}`,
        });
      }
      previousSection = section;

      const validated = toThreeTransform({ x, y, z }, forwardRotation);
      if (!validated.ok) {
        throw new Error(
          `Static seat ${seatId} failed coordinate validation: ${validated.reason}`,
        );
      }

      let coupleGroup: string | null = null;
      if (rowSeatType === "SWEETBOX") {
        const pairStartNumber = s % 2 === 0 ? seatNumber : seatNumber - 1;
        const pairEndNumber = pairStartNumber + 1;
        if (pairEndNumber <= config.seatsPerRow) {
          const leftCode = `${rowLabel}${String(pairStartNumber).padStart(2, "0")}`;
          const rightCode = `${rowLabel}${String(pairEndNumber).padStart(2, "0")}`;
          coupleGroup = `${leftCode}-${rightCode}`;
        }
      }

      const staticSeat: StaticSeat = {
        seatId,
        displayLabel: seatId,
        rowIndex: r,
        rowLabel,
        seatIndexInRow: s,
        seatNumber,
        section,
        seatType: rowSeatType,
        coupleGroup,
        position: validated.transform.position,
        rotation: validated.transform.quaternion,
      };

      const instanceId = seats.length;
      seats.push(staticSeat);
      instanceIdToSeatId.push(seatId);
      seatIdToInstanceId.set(seatId, instanceId);
      seatsById.set(seatId, staticSeat);
      rowPositions.push({ kind: "SEAT", seat: staticSeat });
    }

    rows.push({
      rowIndex: r,
      rowLabel,
      seatType: rowSeatType,
      positions: rowPositions,
    });
  }

  const bounds = computeGrayboxAuditoriumBounds(config);

  return {
    layoutId: spec.layoutId,
    layoutName: spec.layoutName,
    description: spec.description,
    config,
    bounds,
    screenDimensions: {
      width: Number((bounds.width * 0.76).toFixed(4)),
      height: 6.4,
      frameThickness: 0.35,
      stageHeight: 0.55,
      stageDepth: 2.2,
    },
    seats,
    rows,
    mapping: {
      instanceIdToSeatId,
      seatIdToInstanceId,
      seatsById,
    },
  };
}

const builtLayoutsCache = new Map<string, StaticCinemaLayout>();

export function getStaticCinemaLayoutById(
  layoutId: string,
): StaticCinemaLayout {
  const cleanId = layoutId.trim().toLowerCase();
  const cached = builtLayoutsCache.get(cleanId);
  if (cached) {
    return cached;
  }

  const spec =
    STATIC_CINEMA_LAYOUT_SPECS.find((item) => item.layoutId === cleanId) ??
    STATIC_CINEMA_LAYOUT_SPECS[0]!;

  const existingDefault = builtLayoutsCache.get(spec.layoutId);
  if (existingDefault) {
    return existingDefault;
  }

  const built = buildStaticCinemaLayout(spec);
  builtLayoutsCache.set(spec.layoutId, built);
  return built;
}

export function listStaticCinemaLayouts(): readonly StaticCinemaLayout[] {
  return STATIC_CINEMA_LAYOUT_SPECS.map((spec) =>
    getStaticCinemaLayoutById(spec.layoutId),
  );
}

const LARGE_FORMAT_KEYWORDS = [
  "IMAX",
  "STARIUM",
  "SCREENX",
  "4DX",
  "ULTRA",
] as const;

const BOUTIQUE_KEYWORDS = [
  "GOLD CLASS",
  "GOLDCLASS",
  "L'AMOUR",
  "LAMOUR",
  "CINE & FORET",
  "CINE & LIVING",
  "PREMIUM",
  "SWEETBOX",
] as const;

export function resolveStaticCinemaLayout(params?: {
  readonly cinemaId?: string | null | undefined;
  readonly roomName?: string | null | undefined;
  readonly formatName?: string | null | undefined;
}): StaticCinemaLayout {
  const cleanCinema = params?.cinemaId?.trim() || null;
  const cleanRoom = params?.roomName?.trim() || null;
  const cleanFormat = params?.formatName?.trim() || null;

  if (cleanCinema && cleanRoom) {
    const overrideKey = `${cleanCinema}::${cleanRoom.toUpperCase()}`;
    const overrideLayoutId = CINEMA_ROOM_STATIC_OVERRIDES[overrideKey];
    if (overrideLayoutId) {
      return getStaticCinemaLayoutById(overrideLayoutId);
    }
  }

  const combined = [cleanRoom, cleanFormat]
    .filter((v): v is string => Boolean(v))
    .join(" ")
    .toUpperCase();

  if (LARGE_FORMAT_KEYWORDS.some((kw) => combined.includes(kw))) {
    return getStaticCinemaLayoutById("imax-large");
  }

  if (BOUTIQUE_KEYWORDS.some((kw) => combined.includes(kw))) {
    return getStaticCinemaLayoutById("boutique-vip");
  }

  return getStaticCinemaLayoutById("standard-auditorium");
}
