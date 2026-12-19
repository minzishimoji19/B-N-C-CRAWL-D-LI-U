/**
 * Cinema-inspired lighting rig:
 * - Soft ambient & hemisphere bounce illumination so seat colors remain clearly distinguishable.
 * - Screen-bounce directional/point light from the `-Z` screen toward the seating tiers.
 * - Warm overhead aisle fill without expensive real-time shadow maps.
 */

import React from "react";
import type { AuditoriumBounds } from "../camera/cameraTypes";

export interface LightingRigProps {
  readonly bounds: AuditoriumBounds;
}

export function LightingRig({ bounds }: LightingRigProps): React.JSX.Element {
  const [screenX, screenY, screenZ] = bounds.screenCenter;
  const [, seatY, seatZ] = bounds.seatingCenter;

  return (
    <group name="LightingRig">
      <ambientLight intensity={0.55} color="#e2e8f0" />
      <hemisphereLight
        args={["#93c5fd", "#1e293b", 0.5]}
        position={[0, bounds.height, seatZ]}
      />
      {/* Main overhead auditorium house light (unshadowed for high performance across 432 seats) */}
      <directionalLight
        position={[6, bounds.height + 5, seatZ + 6]}
        intensity={0.9}
        color="#f8fafc"
      />
      {/* Secondary fill light from front screen bounce */}
      <pointLight
        position={[screenX, screenY, screenZ + 2.5]}
        intensity={18}
        distance={32}
        decay={1.6}
        color="#7dd3fc"
      />
      {/* Warm rear-house fill light */}
      <pointLight
        position={[0, seatY + 5, seatZ + 5]}
        intensity={12}
        distance={28}
        decay={1.7}
        color="#fde68a"
      />
    </group>
  );
}
