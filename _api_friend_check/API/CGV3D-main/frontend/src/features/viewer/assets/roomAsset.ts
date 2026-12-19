import type { ViewerCoordinateSystemDto } from "../types/viewer.dto";
import { resolveViewerAssetUrl } from "../../../lib/utils/urlRedaction";

export interface RoomAssetContract {
  readonly url: string;
  readonly versionId: string;
  readonly versionNumber?: number | null;
  readonly sha256?: string | null;
  readonly sizeBytes?: number | null;
  readonly coordinateSystem: ViewerCoordinateSystemDto;
  readonly anchors?: Readonly<Record<string, unknown>> | null;
  readonly tokenExpiresAt?: string | null;
}

export interface ViewerModelAssetSource {
  readonly model_available?: boolean;
  readonly model_version_id?: string | null;
  readonly model_version_number?: number | null;
  readonly asset_url?: string | null;
  readonly asset_token_expires_at?: string | null;
  readonly asset_sha256?: string | null;
  readonly asset_size_bytes?: number | null;
  readonly coordinate_system?: ViewerCoordinateSystemDto | null;
}

export function parseRoomAssetContract(
  source: ViewerModelAssetSource | null | undefined,
): RoomAssetContract | null {
  if (
    !source?.model_available ||
    !source.model_version_id ||
    !source.asset_url ||
    !source.coordinate_system
  ) {
    return null;
  }

  return {
    url: source.asset_url,
    versionId: source.model_version_id,
    versionNumber: source.model_version_number ?? null,
    sha256: source.asset_sha256 ?? null,
    sizeBytes: source.asset_size_bytes ?? null,
    coordinateSystem: source.coordinate_system,
    tokenExpiresAt: source.asset_token_expires_at ?? null,
  };
}

export function getRoomAssetIdentity(asset: RoomAssetContract): string {
  return `${asset.versionId}:${asset.sha256 ?? "no-sha256"}`;
}

const DEV_ASSET_URL = "/dev-assets/cgv3d-poc-auditorium.glb";
const DEV_COORDINATE_SYSTEM: ViewerCoordinateSystemDto = {
  handedness: "RIGHT_HANDED",
  up_axis: "+Y",
  forward_axis: "-Z",
  position_unit: "METERS",
  rotation_representation: "UNIT_QUATERNION_XYZW",
  coordinate_space: "MODEL_LOCAL",
  origin_convention: "SCREEN_BOTTOM_CENTER",
};

/**
 * Development-only fixture. Production never receives this value because the
 * branch is compiled from Vite's DEV flag and production assets still use the
 * existing capability URL validator at the API boundary.
 */
export function getDevelopmentRoomAsset(): RoomAssetContract | null {
  if (!import.meta.env.DEV || import.meta.env.VITE_CGV3D_DEV_GLB !== "true") {
    return null;
  }
  return {
    url: DEV_ASSET_URL,
    versionId: "dev-poc-auditorium-v1",
    versionNumber: 1,
    sha256: "dev-poc-static-6172",
    sizeBytes: 6172,
    coordinateSystem: DEV_COORDINATE_SYSTEM,
  };
}

/**
 * Backend-provided assets remain constrained by the existing allowlisted URL
 * validator. The local fixture is intentionally the only dev-only exception.
 */
export function resolveRoomAssetUrl(
  asset: RoomAssetContract,
  apiOrigin?: string,
): RoomAssetContract {
  const isDevFixture =
    import.meta.env.DEV &&
    import.meta.env.VITE_CGV3D_DEV_GLB === "true" &&
    asset.versionId === "dev-poc-auditorium-v1";
  const url = isDevFixture
    ? asset.url
    : resolveViewerAssetUrl(asset.url, apiOrigin);
  return { ...asset, url };
}
