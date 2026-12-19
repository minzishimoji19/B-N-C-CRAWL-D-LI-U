import {
  getRoomAssetIdentity,
  parseRoomAssetContract,
} from "../src/features/viewer/assets/roomAsset";

const coordinateSystem = {
  handedness: "RIGHT_HANDED",
  up_axis: "+Y",
  forward_axis: "-Z",
  position_unit: "METERS",
  rotation_representation: "UNIT_QUATERNION_XYZW",
  coordinate_space: "MODEL_LOCAL",
  origin_convention: "SCREEN_BOTTOM_CENTER",
} as const;

describe("room asset contract", () => {
  it("parses only a complete published viewer model", () => {
    expect(
      parseRoomAssetContract({
        model_available: true,
        model_version_id: "version-1",
        model_version_number: 2,
        asset_url: "/api/v1/assets/room-model-versions/version-1?token=redacted",
        asset_sha256: "abc123",
        asset_size_bytes: 42,
        coordinate_system: coordinateSystem,
      }),
    ).toMatchObject({
      versionId: "version-1",
      versionNumber: 2,
      sha256: "abc123",
      sizeBytes: 42,
    });
  });

  it("rejects unavailable or incomplete assets without inventing fields", () => {
    expect(parseRoomAssetContract({ model_available: false })).toBeNull();
    expect(
      parseRoomAssetContract({
        model_available: true,
        model_version_id: "version-1",
        asset_url: "/asset.glb",
      }),
    ).toBeNull();
  });

  it("changes identity when the published version or checksum changes", () => {
    const asset = parseRoomAssetContract({
      model_available: true,
      model_version_id: "version-1",
      asset_url: "/asset.glb",
      asset_sha256: "abc123",
      coordinate_system: coordinateSystem,
    });
    expect(asset).not.toBeNull();
    expect(getRoomAssetIdentity(asset!)).toBe("version-1:abc123");
  });
});
