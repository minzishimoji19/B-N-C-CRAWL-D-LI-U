/**
 * Auditorium base floor and stepped stadium seating risers in model-local meters.
 */

import React, { useMemo } from "react";
import type { AuditoriumBounds } from "../camera/cameraTypes";
import type { GrayboxRoomConfig } from "../seats/seatTypes";

export interface AuditoriumFloorProps {
  readonly bounds: AuditoriumBounds;
  readonly config: GrayboxRoomConfig;
}

interface RiserTier {
  readonly rowIndex: number;
  readonly yCenter: number;
  readonly height: number;
  readonly zCenter: number;
  readonly depth: number;
}

export function AuditoriumFloor({
  bounds,
  config,
}: AuditoriumFloorProps): React.JSX.Element {
  const screenZ = bounds.screenCenter[2];
  const lastRowZ =
    config.firstRowZ + (config.rowCount - 1) * config.rowSpacing;
  const rearWallZ = lastRowZ + 2.2;
  const floorCenterZ = (screenZ + rearWallZ) * 0.5;

  const risers = useMemo<readonly RiserTier[]>(() => {
    const tiers: RiserTier[] = [];
    for (let r = 0; r < config.rowCount; r += 1) {
      const topY =
        config.firstRowElevationY + r * config.rowElevationStepY;
      const height = Math.max(0.08, topY);
      const zCenter = config.firstRowZ + r * config.rowSpacing;
      tiers.push({
        rowIndex: r,
        yCenter: height * 0.5,
        height,
        zCenter,
        depth: config.rowSpacing * 1.02,
      });
    }
    return tiers;
  }, [config]);

  return (
    <group name="AuditoriumFloor">
      {/* Main sub-floor slab at Y = 0 */}
      <mesh position={[0, -0.1, floorCenterZ]}>
        <boxGeometry args={[bounds.width, 0.2, bounds.depth]} />
        <meshStandardMaterial color="#0f172a" roughness={0.95} metalness={0.05} />
      </mesh>

      {/* Stepped stadium risers beneath each row */}
      {risers.map((tier) => (
        <mesh
          key={tier.rowIndex}
          position={[0, tier.yCenter, tier.zCenter]}
        >
          <boxGeometry
            args={[bounds.width - 0.6, tier.height, tier.depth]}
          />
          <meshStandardMaterial
            color="#162032"
            roughness={0.9}
            metalness={0.05}
          />
        </mesh>
      ))}
    </group>
  );
}
