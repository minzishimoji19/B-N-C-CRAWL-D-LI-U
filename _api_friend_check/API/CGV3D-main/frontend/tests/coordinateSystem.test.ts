import { describe, expect, it } from "vitest";
import {
  isCompatibleCoordinateSystem,
  resolveSeatThreeTransform,
  toThreeTransform,
} from "../src/features/viewer/domain/coordinateSystem";
import { SAMPLE_COORDINATE_SYSTEM } from "./fixtures/backendFixtures";

describe("Domain Logic — coordinateSystem.ts", () => {
  it("converts valid model-local position and unit XYZW quaternion without altering position coordinates", () => {
    const res = toThreeTransform(
      { x: 1.5, y: 0.25, z: -5.75 },
      { x: 0, y: 0, z: 0, w: 1 },
    );

    expect(res.ok).toBe(true);
    if (res.ok) {
      expect(res.transform.position).toEqual({ x: 1.5, y: 0.25, z: -5.75 });
      expect(res.transform.positionTuple).toEqual([1.5, 0.25, -5.75]);
      expect(res.transform.quaternion).toEqual({ x: 0, y: 0, z: 0, w: 1 });
      expect(res.transform.quaternionTuple).toEqual([0, 0, 0, 1]);
    }
  });

  it("normalizes non-unit quaternions to unit length while preserving XYZW order and position", () => {
    const res = toThreeTransform(
      { x: -2.0, y: 1.1, z: -8.0 },
      { x: 0, y: 3, z: 0, w: 4 },
    );

    expect(res.ok).toBe(true);
    if (res.ok) {
      expect(res.transform.position).toEqual({ x: -2.0, y: 1.1, z: -8.0 });
      expect(res.transform.quaternion.x).toBeCloseTo(0, 6);
      expect(res.transform.quaternion.y).toBeCloseTo(0.6, 6);
      expect(res.transform.quaternion.z).toBeCloseTo(0, 6);
      expect(res.transform.quaternion.w).toBeCloseTo(0.8, 6);

      const [qx, qy, qz, qw] = res.transform.quaternionTuple;
      const normSq = qx * qx + qy * qy + qz * qz + qw * qw;
      expect(normSq).toBeCloseTo(1.0, 6);
    }
  });

  it("rejects missing or malformed position data", () => {
    expect(toThreeTransform(null, { x: 0, y: 0, z: 0, w: 1 })).toEqual({
      ok: false,
      code: "MISSING_POSITION",
      reason: expect.any(String),
    });

    expect(
      toThreeTransform({ x: 1, y: 2 }, { x: 0, y: 0, z: 0, w: 1 }),
    ).toEqual({
      ok: false,
      code: "MALFORMED_POSITION",
      reason: expect.any(String),
    });

    expect(toThreeTransform([1, 2], { x: 0, y: 0, z: 0, w: 1 })).toEqual({
      ok: false,
      code: "MALFORMED_POSITION",
      reason: expect.any(String),
    });
  });

  it("rejects NaN and Infinity in position and quaternion coordinates", () => {
    const nanPos = toThreeTransform(
      { x: Number.NaN, y: 0, z: -5 },
      { x: 0, y: 0, z: 0, w: 1 },
    );
    expect(nanPos.ok).toBe(false);
    if (!nanPos.ok) {
      expect(nanPos.code).toBe("NON_FINITE_POSITION");
    }

    const infPos = toThreeTransform(
      { x: 1, y: Number.POSITIVE_INFINITY, z: -5 },
      { x: 0, y: 0, z: 0, w: 1 },
    );
    expect(infPos.ok).toBe(false);
    if (!infPos.ok) {
      expect(infPos.code).toBe("NON_FINITE_POSITION");
    }

    const nanQuat = toThreeTransform(
      { x: 1, y: 0, z: -5 },
      { x: 0, y: Number.NaN, z: 0, w: 1 },
    );
    expect(nanQuat.ok).toBe(false);
    if (!nanQuat.ok) {
      expect(nanQuat.code).toBe("NON_FINITE_QUATERNION");
    }

    const infQuat = toThreeTransform(
      { x: 1, y: 0, z: -5 },
      { x: 0, y: 0, z: 0, w: Number.NEGATIVE_INFINITY },
    );
    expect(infQuat.ok).toBe(false);
    if (!infQuat.ok) {
      expect(infQuat.code).toBe("NON_FINITE_QUATERNION");
    }
  });

  it("validates quaternion component count and rejects zero-length quaternions", () => {
    const threeComp = toThreeTransform({ x: 1, y: 2, z: 3 }, [0, 0, 1]);
    expect(threeComp.ok).toBe(false);
    if (!threeComp.ok) {
      expect(threeComp.code).toBe("INVALID_QUATERNION_COMPONENT_COUNT");
    }

    const zeroQuat = toThreeTransform(
      { x: 1, y: 2, z: 3 },
      { x: 0, y: 0, z: 0, w: 0 },
    );
    expect(zeroQuat.ok).toBe(false);
    if (!zeroQuat.ok) {
      expect(zeroQuat.code).toBe("ZERO_LENGTH_QUATERNION");
    }
  });

  it("never silently invents a transform for an unmapped seat", () => {
    const mappedRes = resolveSeatThreeTransform({
      mapping_status: "MAPPED",
      position: { x: -1.5, y: 0.2, z: -5.0 },
      rotation: { x: 0, y: 0, z: 0, w: 1 },
    });
    expect(mappedRes.ok).toBe(true);

    const unmappedRes = resolveSeatThreeTransform({
      mapping_status: "UNMAPPED",
      position: null,
      rotation: null,
    });
    expect(unmappedRes.ok).toBe(false);
    if (!unmappedRes.ok) {
      expect(unmappedRes.code).toBe("SEAT_NOT_MAPPED");
    }
  });

  it("verifies canonical coordinate system metadata compatibility", () => {
    expect(isCompatibleCoordinateSystem(SAMPLE_COORDINATE_SYSTEM)).toBe(true);
  });
});
