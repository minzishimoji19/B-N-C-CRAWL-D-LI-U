import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import {
  computeCameraPose,
  MAX_FLOOR_SAFE_POLAR_ANGLE,
  SEATED_EYE_HEIGHT_OFFSET_METERS,
} from "../src/features/viewer/camera/cameraPresets";
import { ALL_CAMERA_MODES } from "../src/features/viewer/camera/cameraTypes";
import { ViewerCanvas } from "../src/features/viewer/components/ViewerCanvas";
import { ViewerStats } from "../src/features/viewer/components/ViewerStats";
import { ViewerToolbar } from "../src/features/viewer/components/ViewerToolbar";
import { toThreeTransform } from "../src/features/viewer/domain/coordinateSystem";
import {
  computeGrayboxAuditoriumBounds,
  getDefaultGrayboxRoomFixture,
} from "../src/features/viewer/fixtures/grayboxRoomFixture";
import { ROOM_SCENE_ROOT_TRANSFORM } from "../src/features/viewer/scene/RoomSceneRoot";
import { createSeatGeometryParts } from "../src/features/viewer/seats/seatGeometry";
import {
  applyGrayboxInstanceClick,
  applyGrayboxInstanceHover,
  resolveSyntheticSeatFromInstanceId,
} from "../src/features/viewer/seats/SeatInteractionLayer";
import {
  DEFAULT_GRAYBOX_ROOM_CONFIG,
  generateGrayboxSeatLayout,
} from "../src/features/viewer/seats/seatLayoutGenerator";
import {
  createSeatMaterialSet,
  resolveSyntheticSeatVisualState,
} from "../src/features/viewer/seats/seatMaterials";
import { createViewerStore } from "../src/features/viewer/store/viewerStore";

describe("Sprint 2.3 — 3D Viewer Engine & Procedural Graybox Auditorium", () => {
  // -------------------------------------------------------------------------
  // 1. Procedural Seat Layout Tests
  // -------------------------------------------------------------------------
  describe("Procedural Seat Layout Generator", () => {
    it("generates a deterministic layout of 432 synthetic seats (>= 400 target) with unique GBX- IDs", () => {
      const run1 = generateGrayboxSeatLayout();
      const run2 = generateGrayboxSeatLayout();

      expect(run1.seats.length).toBe(432);
      expect(run1.seats.length).toBeGreaterThanOrEqual(400);
      expect(run1.seats).toEqual(run2.seats);
      expect(run1.mapping.instanceIdToSeatId).toEqual(
        run2.mapping.instanceIdToSeatId,
      );

      const seenIds = new Set<string>();
      for (const seat of run1.seats) {
        expect(seat.isSyntheticGraybox).toBe(true);
        expect(seat.syntheticSeatId).toMatch(/^GBX-R\d{2}-S\d{2}$/);
        expect(seenIds.has(seat.syntheticSeatId)).toBe(false);
        seenIds.add(seat.syntheticSeatId);
      }
      expect(seenIds.size).toBe(432);
    });

    it("produces valid row and seat indexes, symmetric banks, and clear aisle gaps", () => {
      const { config, seats } = generateGrayboxSeatLayout();
      const firstRowSeats = seats.filter((s) => s.rowIndex === 0);
      expect(firstRowSeats).toHaveLength(config.seatsPerRow);

      // Verify 0-based seatIndexInRow and 1-based seatNumber
      firstRowSeats.forEach((seat, idx) => {
        expect(seat.seatIndexInRow).toBe(idx);
        expect(seat.seatNumber).toBe(idx + 1);
        expect(seat.rowLabel).toBe("A");
      });

      // Verify symmetry around X = 0
      const leftmost = firstRowSeats[0]!;
      const rightmost = firstRowSeats[firstRowSeats.length - 1]!;
      expect(leftmost.position.x).toBeCloseTo(-rightmost.position.x, 4);

      // Verify internal aisle gaps between LEFT_BANK -> CENTER_BANK and CENTER_BANK -> RIGHT_BANK
      let aisleGapCount = 0;
      for (let i = 1; i < firstRowSeats.length; i += 1) {
        const prev = firstRowSeats[i - 1]!;
        const curr = firstRowSeats[i]!;
        const deltaX = curr.position.x - prev.position.x;

        if (prev.section !== curr.section) {
          aisleGapCount += 1;
          expect(deltaX).toBeGreaterThan(
            config.seatSpacing + config.aisleWidth * 0.9,
          );
        } else {
          expect(deltaX).toBeCloseTo(config.seatSpacing, 4);
        }
      }
      expect(aisleGapCount).toBe(2);
    });

    it("positions all seats in front of the -Z cinema screen with stepped +Y elevation and -Z facing orientation", () => {
      const fixture = getDefaultGrayboxRoomFixture();
      const screenZ = fixture.bounds.screenCenter[2];

      for (const seat of fixture.seats) {
        // Every seat is at a greater Z coordinate than the front -Z screen
        expect(seat.position.z).toBeGreaterThan(screenZ);
        expect(seat.position.y).toBeGreaterThanOrEqual(
          fixture.config.firstRowElevationY,
        );
        // Unit identity quaternion (0, 0, 0, 1) faces -Z in Three.js right-handed space
        expect(seat.rotation).toEqual({ x: 0, y: 0, z: 0, w: 1 });
      }

      // Back row is higher (+Y) and further back (+Z) than front row
      const frontRowSeat = fixture.seats[0]!;
      const backRowSeat = fixture.seats[fixture.seats.length - 1]!;
      expect(backRowSeat.position.y).toBeGreaterThan(frontRowSeat.position.y);
      expect(backRowSeat.position.z).toBeGreaterThan(frontRowSeat.position.z);
    });
  });

  // -------------------------------------------------------------------------
  // 2. Coordinate System Contract Tests
  // -------------------------------------------------------------------------
  describe("Coordinate System & Root Transform Contract", () => {
    it("enforces identity transform on RoomSceneRoot (position [0,0,0], rotation [0,0,0], scale [1,1,1])", () => {
      expect(ROOM_SCENE_ROOT_TRANSFORM.position).toEqual([0, 0, 0]);
      expect(ROOM_SCENE_ROOT_TRANSFORM.rotation).toEqual([0, 0, 0]);
      expect(ROOM_SCENE_ROOT_TRANSFORM.scale).toEqual([1, 1, 1]);
      expect(ROOM_SCENE_ROOT_TRANSFORM.quaternion).toEqual([0, 0, 0, 1]);
    });

    it("validates every generated graybox seat coordinate in model-local meters via toThreeTransform()", () => {
      const { seats } = getDefaultGrayboxRoomFixture();
      for (const seat of seats) {
        const res = toThreeTransform(seat.position, seat.rotation);
        expect(res.ok).toBe(true);
        if (res.ok) {
          expect(res.transform.position).toEqual(seat.position);
          expect(res.transform.quaternionTuple).toEqual([0, 0, 0, 1]);
        }
      }
    });
  });

  // -------------------------------------------------------------------------
  // 3. Instanced Seat Interaction & Store Isolation Tests
  // -------------------------------------------------------------------------
  describe("Seat Interaction Adapter & Store Isolation", () => {
    it("maps instance indices accurately to synthetic seats and rejects invalid/out-of-bounds indices", () => {
      const { mapping, seats } = getDefaultGrayboxRoomFixture();

      const first = resolveSyntheticSeatFromInstanceId(0, mapping);
      expect(first?.syntheticSeatId).toBe("GBX-R01-S01");
      expect(first?.seat).toBe(seats[0]);

      const last = resolveSyntheticSeatFromInstanceId(431, mapping);
      expect(last?.syntheticSeatId).toBe("GBX-R18-S24");
      expect(last?.seat).toBe(seats[431]);

      expect(resolveSyntheticSeatFromInstanceId(-1, mapping)).toBeNull();
      expect(resolveSyntheticSeatFromInstanceId(432, mapping)).toBeNull();
      expect(resolveSyntheticSeatFromInstanceId(null, mapping)).toBeNull();
      expect(resolveSyntheticSeatFromInstanceId(undefined, mapping)).toBeNull();
    });

    it("updates hover state, toggles selection without duplicates, and ignores empty-space clicks", () => {
      const store = createViewerStore();

      // Hover instance 0 -> GBX-R01-S01
      const hoverId = applyGrayboxInstanceHover(
        0,
        store.getState().grayboxFixture.mapping,
      );
      expect(hoverId).toBe("GBX-R01-S01");
      store.setHoveredSyntheticSeat(hoverId);
      expect(store.getState().hoveredSyntheticSeatId).toBe("GBX-R01-S01");

      // Direct pure click helper verification
      const pureClick = applyGrayboxInstanceClick(
        0,
        store.getState().grayboxFixture.mapping,
        new Set(),
      );
      expect(pureClick.changed).toBe(true);
      expect(pureClick.action).toBe("SELECTED");
      expect(pureClick.toggledSeatId).toBe("GBX-R01-S01");

      // Click instance 0 -> selects GBX-R01-S01
      expect(store.toggleSyntheticSeatByInstanceId(0)).toBe(true);
      expect(
        store.getState().selectedSyntheticSeatIds.has("GBX-R01-S01"),
      ).toBe(true);
      expect(store.getState().selectedSyntheticSeatIds.size).toBe(1);

      // Empty-space click (null / undefined / out-of-bounds) does not alter selection
      expect(store.toggleSyntheticSeatByInstanceId(null)).toBe(false);
      expect(store.toggleSyntheticSeatByInstanceId(undefined)).toBe(false);
      expect(store.toggleSyntheticSeatByInstanceId(999)).toBe(false);
      expect(store.getState().selectedSyntheticSeatIds.size).toBe(1);

      // Click instance 10 -> selects second seat
      expect(store.toggleSyntheticSeatByInstanceId(10)).toBe(true);
      expect(store.getState().selectedSyntheticSeatIds.size).toBe(2);

      // Clicking instance 0 again deselects GBX-R01-S01 cleanly
      expect(store.toggleSyntheticSeatByInstanceId(0)).toBe(true);
      expect(
        store.getState().selectedSyntheticSeatIds.has("GBX-R01-S01"),
      ).toBe(false);
      expect(store.getState().selectedSyntheticSeatIds.size).toBe(1);

      // Static layout selection remains untouched (isolated from synthetic graybox state)
      expect(store.getState().selectedSeatIds.size).toBe(0);
    });

    it("resolves visual states (AVAILABLE, HOVERED, SELECTED) with SELECTED taking precedence over HOVERED", () => {
      const selected = new Set<string>(["GBX-R02-S05"]);
      expect(
        resolveSyntheticSeatVisualState("GBX-R01-S01", null, selected),
      ).toBe("AVAILABLE");
      expect(
        resolveSyntheticSeatVisualState("GBX-R01-S01", "GBX-R01-S01", selected),
      ).toBe("HOVERED");
      expect(
        resolveSyntheticSeatVisualState("GBX-R02-S05", "GBX-R02-S05", selected),
      ).toBe("SELECTED");
    });
  });

  // -------------------------------------------------------------------------
  // 4. Camera System Tests
  // -------------------------------------------------------------------------
  describe("Camera Preset System", () => {
    it("supports all three camera modes deterministically and prevents camera from clipping below the floor", () => {
      const bounds = computeGrayboxAuditoriumBounds(
        DEFAULT_GRAYBOX_ROOM_CONFIG,
      );

      expect(ALL_CAMERA_MODES).toEqual([
        "REAR_CENTER", "FRONT_CENTER", "SIDE_VIEW",
        "OVERVIEW",
        "SEAT_SELECTION",
        "FIRST_PERSON_PREVIEW",
      ]);

      for (const mode of ALL_CAMERA_MODES) {
        const poseA = computeCameraPose(mode, bounds, null);
        const poseB = computeCameraPose(mode, bounds, null);
        expect(poseA).toEqual(poseB);
        expect(poseA.position[1]).toBeGreaterThan(bounds.floorY);
        expect(poseA.maxPolarAngle).toBeLessThanOrEqual(
          MAX_FLOOR_SAFE_POLAR_ANGLE,
        );
      }
    });

    it("computes FIRST_PERSON_PREVIEW from the selected synthetic seat eye level looking toward -Z screen, with safe fallback when unselected", () => {
      const fixture = getDefaultGrayboxRoomFixture();
      const { bounds, seats } = fixture;

      // Without a selected seat -> falls back to seating center + eye height offset
      const fallbackPose = computeCameraPose(
        "FIRST_PERSON_PREVIEW",
        bounds,
        null,
      );
      expect(fallbackPose.usedFallbackSeat).toBe(true);
      expect(fallbackPose.position[0]).toBeCloseTo(bounds.seatingCenter[0], 4);
      expect(fallbackPose.position[1]).toBeCloseTo(
        bounds.seatingCenter[1] + SEATED_EYE_HEIGHT_OFFSET_METERS,
        4,
      );
      expect(fallbackPose.position[2]).toBeCloseTo(bounds.seatingCenter[2], 4);
      expect(fallbackPose.target).toEqual(bounds.screenCenter);
      // Camera looks in -Z direction (target Z < camera eye Z)
      expect(fallbackPose.target[2]).toBeLessThan(fallbackPose.position[2]);

      // With a selected seat -> camera positioned at seat + seated eye level
      const chosenSeat = seats[100]!;
      const seatPose = computeCameraPose(
        "FIRST_PERSON_PREVIEW",
        bounds,
        chosenSeat.position,
      );
      expect(seatPose.usedFallbackSeat).toBe(false);
      expect(seatPose.position[0]).toBeCloseTo(chosenSeat.position.x, 4);
      expect(seatPose.position[1]).toBeCloseTo(
        chosenSeat.position.y + SEATED_EYE_HEIGHT_OFFSET_METERS,
        4,
      );
      expect(seatPose.position[2]).toBeCloseTo(chosenSeat.position.z, 4);
      expect(seatPose.target).toEqual(bounds.screenCenter);
      expect(seatPose.enablePan).toBe(false);
      expect(seatPose.enableZoom).toBe(false);
    });
  });

  // -------------------------------------------------------------------------
  // 5. Component, Toolbar, WebGL Fallback & Resource Disposal Tests
  // -------------------------------------------------------------------------
  describe("Viewer UI Components & Resource Lifecycle", () => {
    it("renders ViewerToolbar outside Canvas, switches camera modes, and updates selected seat counts", async () => {
      const user = userEvent.setup();
      const store = createViewerStore();
      store.setViewerMode("GRAYBOX_SANDBOX");

      render(
        <div>
          <ViewerToolbar store={store} />
          <ViewerStats store={store} />
        </div>,
      );

      expect(
        screen.getByTestId("selected-synthetic-seat-count"),
      ).toHaveTextContent("0");
      expect(
        screen.getByTestId("selected-synthetic-seat-ids"),
      ).toHaveTextContent("Chưa chọn");

      // Switch camera modes via toolbar buttons
      await user.click(screen.getByRole("button", { name: "Seat Selection" }));
      expect(store.getState().cameraMode).toBe("SEAT_SELECTION");

      await user.click(
        screen.getByRole("button", { name: "First Person Preview" }),
      );
      expect(store.getState().cameraMode).toBe("FIRST_PERSON_PREVIEW");

      await user.click(screen.getByRole("button", { name: "Overview" }));
      expect(store.getState().cameraMode).toBe("OVERVIEW");

      // Reset camera increments counter
      const initialCounter = store.getState().cameraResetCounter;
      await user.click(screen.getByRole("button", { name: "Reset Camera" }));
      expect(store.getState().cameraResetCounter).toBe(initialCounter + 1);

      // Select two synthetic seats in store and verify toolbar updates reactively
      act(() => {
        store.toggleSyntheticSeat("GBX-R03-S08");
        store.toggleSyntheticSeat("GBX-R03-S09");
      });

      expect(
        screen.getByTestId("selected-synthetic-seat-count"),
      ).toHaveTextContent("2");
      expect(
        screen.getByTestId("selected-synthetic-seat-ids"),
      ).toHaveTextContent("GBX-R03-S08, GBX-R03-S09");

      // Clear selection button
      await user.click(screen.getByRole("button", { name: "Bỏ chọn tất cả" }));
      expect(
        screen.getByTestId("selected-synthetic-seat-count"),
      ).toHaveTextContent("0");
    });

    it("displays graceful WebGL unavailable fallback when WebGL is unsupported", () => {
      const store = createViewerStore();
      render(<ViewerCanvas store={store} webglSupportedOverride={false} />);

      const fallback = screen.getByTestId("webgl-unavailable-fallback");
      expect(fallback).toBeInTheDocument();
      expect(fallback).toHaveTextContent(/3D WebGL Renderer Unavailable/i);
      expect(fallback).toHaveTextContent(/Sơ đồ phòng chiếu tĩnh đã sẵn sàng/i);
    });

    it("creates and disposes reusable seat geometries and materials cleanly", () => {
      const geomParts = createSeatGeometryParts(DEFAULT_GRAYBOX_ROOM_CONFIG);
      expect(
        geomParts.cushionAndBackrestGeometry.getAttribute("position")?.count,
      ).toBeGreaterThan(0);
      expect(
        geomParts.armrestsGeometry.getAttribute("position")?.count,
      ).toBeGreaterThan(0);
      expect(() => geomParts.dispose()).not.toThrow();

      const matSet = createSeatMaterialSet();
      expect(matSet.bodyMaterial).toBeDefined();
      expect(matSet.armrestMaterial).toBeDefined();
      expect(() => matSet.dispose()).not.toThrow();
    });
  });
});
