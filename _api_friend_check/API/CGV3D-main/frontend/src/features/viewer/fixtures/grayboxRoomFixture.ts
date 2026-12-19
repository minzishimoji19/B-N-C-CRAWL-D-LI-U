/**
 * Deterministic graybox auditorium fixture (432 synthetic seats across 18 stepped rows)
 * and physical auditorium dimensions in model-local meters.
 */

import type { AuditoriumBounds } from "../camera/cameraTypes";
import {
  DEFAULT_GRAYBOX_ROOM_CONFIG,
  generateGrayboxSeatLayout,
} from "../seats/seatLayoutGenerator";
import type {
  GrayboxRoomConfig,
  SeatInstanceMapping,
  SyntheticGrayboxSeat,
} from "../seats/seatTypes";

export interface GrayboxRoomFixture {
  readonly config: GrayboxRoomConfig;
  readonly bounds: AuditoriumBounds;
  readonly seats: readonly SyntheticGrayboxSeat[];
  readonly mapping: SeatInstanceMapping;
  readonly screenDimensions: {
    readonly width: number;
    readonly height: number;
    readonly frameThickness: number;
    readonly stageHeight: number;
    readonly stageDepth: number;
  };
}

export function computeGrayboxAuditoriumBounds(
  config: GrayboxRoomConfig = DEFAULT_GRAYBOX_ROOM_CONFIG,
): AuditoriumBounds {
  const seatingSpanX =
    config.seatsPerRow * config.seatSpacing + config.aisleWidth * 2;
  const totalWidth = Number(
    (seatingSpanX + config.sideAisleWidth * 2 + 2.4).toFixed(4),
  );

  const lastRowZ =
    config.firstRowZ + (config.rowCount - 1) * config.rowSpacing;
  const screenZ = config.firstRowZ - 6.8;
  const rearWallZ = lastRowZ + 2.2;
  const totalDepth = Number((rearWallZ - screenZ).toFixed(4));

  const lastRowY =
    config.firstRowElevationY +
    (config.rowCount - 1) * config.rowElevationStepY;
  const ceilingHeight = Number((lastRowY + 4.4).toFixed(4));

  const seatingCenterZ = Number(((config.firstRowZ + lastRowZ) * 0.5).toFixed(4));
  const seatingCenterY = Number(
    ((config.firstRowElevationY + lastRowY) * 0.5 + 0.4).toFixed(4),
  );

  const screenCenterY = Number((ceilingHeight * 0.48).toFixed(4));

  return {
    width: totalWidth,
    depth: totalDepth,
    height: ceilingHeight,
    floorY: 0,
    screenCenter: [0, screenCenterY, Number(screenZ.toFixed(4))],
    seatingCenter: [0, seatingCenterY, seatingCenterZ],
  };
}

let cachedDefaultFixture: GrayboxRoomFixture | null = null;

export function getDefaultGrayboxRoomFixture(): GrayboxRoomFixture {
  if (cachedDefaultFixture) {
    return cachedDefaultFixture;
  }

  const generated = generateGrayboxSeatLayout(DEFAULT_GRAYBOX_ROOM_CONFIG);
  const bounds = computeGrayboxAuditoriumBounds(generated.config);

  cachedDefaultFixture = {
    config: generated.config,
    bounds,
    seats: generated.seats,
    mapping: generated.mapping,
    screenDimensions: {
      width: Number((bounds.width * 0.76).toFixed(4)),
      height: 6.4,
      frameThickness: 0.35,
      stageHeight: 0.55,
      stageDepth: 2.2,
    },
  };

  return cachedDefaultFixture;
}
