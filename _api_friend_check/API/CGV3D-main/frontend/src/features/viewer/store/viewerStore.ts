/**
 * Frontend Viewer State Store (`viewerStore.ts`).
 *
 * Strictly separates:
 * 1. **Static Cinema Layout (`staticLayout`)**:
 *    Physical auditorium structure, 3D seat geometry coordinates, rows, and seat categories
 *    (`STANDARD`, `VIP`, `SWEETBOX`). Never contains real-time availability or snapshots.
 * 2. **User Seat Selection (`selectedSeatIds`, `hoveredSeatId`, `selectionSummary`)**:
 *    In-memory customer seat preferences selected in 3D or 2D to forward via Zalo.
 * 3. **3D Camera, Performance & Engineering Graybox Diagnostics State**:
 *    Camera presets (`OVERVIEW`, `SEAT_SELECTION`, `FIRST_PERSON_PREVIEW`), reset counter,
 *    and isolated procedural graybox engine fixture (`grayboxFixture`) for unit tests.
 */

import type { CameraMode } from "../camera/cameraTypes";
import {
  getDefaultGrayboxRoomFixture,
  type GrayboxRoomFixture,
} from "../fixtures/grayboxRoomFixture";
import {
  INITIAL_VIEWER_PERFORMANCE_METRICS,
  type ViewerPerformanceMetrics,
} from "../hooks/useViewerPerformance";
import {
  getStaticCinemaLayoutById,
  resolveStaticCinemaLayout,
  type StaticCinemaLayout,
  type StaticSeat,
} from "../layout/staticCinemaLayout";
import { applyGrayboxInstanceClick } from "../seats/SeatInteractionLayer";
import {
  computeUserSeatSelectionSummary,
  toggleStaticSeatSelection,
  type UserSeatSelectionSummary,
} from "../selection/userSeatSelection";

export type ViewerViewMode = "COMBINED" | "3D" | "2D";

export interface ViewerStoreState {
  // 1. Static Cinema Layout (physical auditorium & seat structure only)
  readonly staticLayout: StaticCinemaLayout;

  // 2. User Seat Selection (in-memory frontend selection state)
  readonly selectedSeatIds: ReadonlySet<string>;
  readonly hoveredSeatId: string | null;
  readonly selectionSummary: UserSeatSelectionSummary;

  // 3. UI, Camera & Performance Diagnostics State
  readonly activeViewMode: ViewerViewMode;
  readonly cameraMode: CameraMode;
  readonly cameraResetCounter: number;
  readonly showPerformanceStats: boolean;
  readonly performanceMetrics: ViewerPerformanceMetrics;

  // 4. Isolated Graybox Engine Fixture (preserved for low-level 3D engine unit tests)
  readonly viewerMode: "STATIC_LAYOUT" | "GRAYBOX_SANDBOX";
  readonly grayboxFixture: GrayboxRoomFixture;
  readonly selectedSyntheticSeatIds: ReadonlySet<string>;
  readonly hoveredSyntheticSeatId: string | null;
}

export type ViewerStoreListener = () => void;

function createInitialState(): ViewerStoreState {
  const defaultLayout = getStaticCinemaLayoutById("standard-auditorium");
  const defaultFixture = getDefaultGrayboxRoomFixture();
  const emptySelection = new Set<string>();

  return {
    staticLayout: defaultLayout,
    selectedSeatIds: emptySelection,
    hoveredSeatId: null,
    selectionSummary: computeUserSeatSelectionSummary(
      emptySelection,
      defaultLayout,
    ),

    activeViewMode: "COMBINED",
    cameraMode: "OVERVIEW",
    cameraResetCounter: 0,
    showPerformanceStats: false,
    performanceMetrics: {
      ...INITIAL_VIEWER_PERFORMANCE_METRICS,
      renderedSeatCount: defaultLayout.seats.length,
    },

    viewerMode: "STATIC_LAYOUT",
    grayboxFixture: defaultFixture,
    selectedSyntheticSeatIds: new Set<string>(),
    hoveredSyntheticSeatId: null,
  };
}

export class ViewerStore {
  private state: ViewerStoreState = createInitialState();
  private readonly listeners = new Set<ViewerStoreListener>();

  public getState = (): ViewerStoreState => {
    return this.state;
  };

  public subscribe = (listener: ViewerStoreListener): (() => void) => {
    this.listeners.add(listener);
    return () => {
      this.listeners.delete(listener);
    };
  };

  private setState(partial: Partial<ViewerStoreState>): void {
    this.state = {
      ...this.state,
      ...partial,
    };
    for (const listener of this.listeners) {
      listener();
    }
  }

  // -------------------------------------------------------------------------
  // 1. Static Cinema Layout Actions
  // -------------------------------------------------------------------------

  public setStaticLayout(
    layout: StaticCinemaLayout,
    options?: { readonly preserveMatchingSeats?: boolean },
  ): void {
    const nextSelected = new Set<string>();
    if (options?.preserveMatchingSeats) {
      for (const id of this.state.selectedSeatIds) {
        if (layout.mapping.seatsById.has(id)) {
          nextSelected.add(id);
        }
      }
    }

    const nextHover =
      this.state.hoveredSeatId &&
      layout.mapping.seatsById.has(this.state.hoveredSeatId)
        ? this.state.hoveredSeatId
        : null;

    this.setState({
      viewerMode: "STATIC_LAYOUT",
      staticLayout: layout,
      selectedSeatIds: nextSelected,
      hoveredSeatId: nextHover,
      selectionSummary: computeUserSeatSelectionSummary(nextSelected, layout),
      performanceMetrics: {
        ...this.state.performanceMetrics,
        renderedSeatCount: layout.seats.length,
      },
    });
  }

  public configureRoomForShowtime(params?: {
    readonly cinemaId?: string | null | undefined;
    readonly roomName?: string | null | undefined;
    readonly formatName?: string | null | undefined;
    readonly preserveSelection?: boolean | undefined;
  }): StaticCinemaLayout {
    const resolved = resolveStaticCinemaLayout(params);
    this.setStaticLayout(resolved, {
      preserveMatchingSeats: params?.preserveSelection ?? false,
    });
    return resolved;
  }

  public setViewerMode(mode: "STATIC_LAYOUT" | "GRAYBOX_SANDBOX"): void {
    if (mode === this.state.viewerMode) {
      return;
    }
    this.setState({ viewerMode: mode });
  }

  // -------------------------------------------------------------------------
  // 2. User Seat Selection Actions
  // -------------------------------------------------------------------------

  public toggleSeat(seatId: string): boolean {
    const res = toggleStaticSeatSelection(
      seatId,
      this.state.selectedSeatIds,
      this.state.staticLayout,
    );
    if (!res.changed) {
      return false;
    }
    this.setState({
      selectedSeatIds: res.nextSelectedIds,
      selectionSummary: computeUserSeatSelectionSummary(
        res.nextSelectedIds,
        this.state.staticLayout,
      ),
    });
    return true;
  }

  public toggleSeatByInstanceId(instanceId: number | undefined | null): boolean {
    if (
      typeof instanceId !== "number" ||
      instanceId < 0 ||
      instanceId >= this.state.staticLayout.mapping.instanceIdToSeatId.length
    ) {
      return false;
    }
    const seatId = this.state.staticLayout.mapping.instanceIdToSeatId[instanceId];
    if (!seatId) {
      return false;
    }
    return this.toggleSeat(seatId);
  }

  public selectSeat(seatId: string): boolean {
    const cleanId = seatId.trim();
    if (this.state.selectedSeatIds.has(cleanId)) {
      return true;
    }
    return this.toggleSeat(cleanId);
  }

  public deselectSeat(seatId: string): boolean {
    const cleanId = seatId.trim();
    if (!this.state.selectedSeatIds.has(cleanId)) {
      return true;
    }
    return this.toggleSeat(cleanId);
  }

  public clearSelection(): void {
    if (this.state.selectedSeatIds.size === 0) {
      return;
    }
    const empty = new Set<string>();
    this.setState({
      selectedSeatIds: empty,
      selectionSummary: computeUserSeatSelectionSummary(
        empty,
        this.state.staticLayout,
      ),
    });
  }

  public setHoveredSeat(seatId: string | null): void {
    const clean = seatId?.trim() || null;
    if (
      clean !== null &&
      !this.state.staticLayout.mapping.seatsById.has(clean)
    ) {
      return;
    }
    if (clean === this.state.hoveredSeatId) {
      return;
    }
    this.setState({
      hoveredSeatId: clean,
    });
  }

  public isSeatSelected(seatId: string): boolean {
    return this.state.selectedSeatIds.has(seatId.trim());
  }

  public getSelectedSeats(): readonly StaticSeat[] {
    return this.state.selectionSummary.selectedSeats;
  }

  public getSelectionSummary(): UserSeatSelectionSummary {
    return this.state.selectionSummary;
  }

  public setActiveViewMode(mode: ViewerViewMode): void {
    if (mode === this.state.activeViewMode) {
      return;
    }
    this.setState({ activeViewMode: mode });
  }

  // -------------------------------------------------------------------------
  // 3. Camera, Performance & Graybox Engine Actions
  // -------------------------------------------------------------------------

  public setHoveredSyntheticSeat(syntheticSeatId: string | null): void {
    const clean = syntheticSeatId?.trim() || null;
    if (
      clean !== null &&
      !this.state.grayboxFixture.mapping.seatsById.has(clean)
    ) {
      return;
    }
    if (clean === this.state.hoveredSyntheticSeatId) {
      return;
    }
    this.setState({
      hoveredSyntheticSeatId: clean,
    });
  }

  public toggleSyntheticSeat(syntheticSeatId: string): boolean {
    const clean = syntheticSeatId.trim();
    const instanceId =
      this.state.grayboxFixture.mapping.seatIdToInstanceId.get(clean);
    if (instanceId === undefined) {
      return false;
    }
    return this.toggleSyntheticSeatByInstanceId(instanceId);
  }

  public toggleSyntheticSeatByInstanceId(
    instanceId: number | undefined | null,
  ): boolean {
    const res = applyGrayboxInstanceClick(
      instanceId,
      this.state.grayboxFixture.mapping,
      this.state.selectedSyntheticSeatIds,
    );
    if (!res.changed) {
      return false;
    }
    this.setState({
      selectedSyntheticSeatIds: res.nextSelectedIds,
    });
    return true;
  }

  public clearSyntheticSelection(): void {
    if (this.state.selectedSyntheticSeatIds.size === 0) {
      return;
    }
    this.setState({
      selectedSyntheticSeatIds: new Set<string>(),
    });
  }

  public setCameraMode(mode: CameraMode): void {
    if (mode === this.state.cameraMode) {
      return;
    }
    this.setState({
      cameraMode: mode,
    });
  }

  public resetCamera(): void {
    this.setState({
      cameraResetCounter: this.state.cameraResetCounter + 1,
    });
  }

  public setShowPerformanceStats(show: boolean): void {
    if (show === this.state.showPerformanceStats) {
      return;
    }
    this.setState({
      showPerformanceStats: show,
    });
  }

  public updatePerformanceMetrics(metrics: ViewerPerformanceMetrics): void {
    const prev = this.state.performanceMetrics;
    if (
      prev.drawCalls === metrics.drawCalls &&
      prev.triangles === metrics.triangles &&
      prev.geometries === metrics.geometries &&
      prev.renderedSeatCount === metrics.renderedSeatCount &&
      prev.instancedBatchCount === metrics.instancedBatchCount &&
      prev.lastFrameTimeMs === metrics.lastFrameTimeMs
    ) {
      return;
    }
    this.setState({
      performanceMetrics: metrics,
    });
  }

  public reset(): void {
    this.state = createInitialState();
    for (const listener of this.listeners) {
      listener();
    }
  }
}

export function createViewerStore(): ViewerStore {
  return new ViewerStore();
}

export const viewerStore = createViewerStore();
