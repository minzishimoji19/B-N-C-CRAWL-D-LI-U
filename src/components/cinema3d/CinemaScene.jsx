import React, { memo, useCallback, useEffect, useMemo, useRef, useState } from 'react';
import * as THREE from 'three';
import { Canvas, useFrame, useThree } from '@react-three/fiber';
import { Camera, Film, RefreshCw, Sun } from 'lucide-react';
import Cinema3DErrorBoundary from './Cinema3DErrorBoundary';
import CinemaRoom from './CinemaRoom';
import SeatGrid from './SeatGrid';
import CameraController, { CAMERA_PRESETS } from './CameraController';
import { getStandardAuditoriumLayout } from '../../config/cinemaFormats';

// Đường dẫn ảnh tĩnh tùy chỉnh cho màn chiếu 3D (VD: '/images/screen.jpg'); để trống để tự động lấy ảnh phim
export const CUSTOM_SCREEN_IMAGE = '';

const TIER_LABELS = {
  standard: 'Thường',
  vip: 'VIP',
  sweetbox: 'Sweetbox',
};

// Ánh sáng nền nhẹ & cân đối (không shadow map, không pointLight, không post-processing)
const TheaterLighting = memo(function TheaterLighting({ lightingMode, formatConfig }) {
  const isMovieMode = lightingMode === 'movie';
  const { gl, invalidate } = useThree();

  const ambientRef = useRef(null);
  const hemiRef = useRef(null);
  const ceilingDirRef = useRef(null);
  const screenRimRef = useRef(null);

  useEffect(() => {
    invalidate();
  }, [isMovieMode, invalidate]);

  useFrame((_, delta) => {
    const alpha = 1 - Math.exp(-3.8 * Math.min(delta, 0.05));
    let dirty = false;

    const lerpVal = (curr, target, eps = 0.003) => {
      if (Math.abs(curr - target) > eps) {
        dirty = true;
        return THREE.MathUtils.lerp(curr, target, alpha);
      }
      if (curr !== target) {
        dirty = true;
        return target;
      }
      return curr;
    };

    if (ambientRef.current) {
      ambientRef.current.intensity = lerpVal(
        ambientRef.current.intensity,
        isMovieMode ? 0.06 : 0.72
      );
    }
    if (hemiRef.current) {
      hemiRef.current.intensity = lerpVal(
        hemiRef.current.intensity,
        isMovieMode ? 0.05 : 1.65
      );
    }
    if (ceilingDirRef.current) {
      ceilingDirRef.current.intensity = lerpVal(
        ceilingDirRef.current.intensity,
        isMovieMode ? 0.0 : 2.0
      );
    }
    if (screenRimRef.current) {
      screenRimRef.current.intensity = lerpVal(
        screenRimRef.current.intensity,
        isMovieMode ? 0.55 : 0.22
      );
    }

    gl.toneMappingExposure = lerpVal(
      gl.toneMappingExposure,
      isMovieMode ? 0.92 : 1.15
    );

    if (dirty) invalidate();
  });

  const roomH = formatConfig?.room?.height ?? 7.8;

  return (
    <>
      <ambientLight ref={ambientRef} intensity={0.72} color="#fff7ed" />
      <hemisphereLight ref={hemiRef} args={['#fff6e8', '#3a3034', 1.65]} />
      <directionalLight
        ref={ceilingDirRef}
        position={[1.5, roomH - 0.6, 2.5]}
        intensity={2.0}
        color="#fff3de"
      />
      <directionalLight
        ref={screenRimRef}
        position={[
          0,
          formatConfig?.screen?.centerY ?? 4.2,
          (formatConfig?.screen?.z ?? -9.45) + 0.45,
        ]}
        intensity={0.22}
        color="#cde0ff"
      />
    </>
  );
});

function DemandInvalidator({ depsKey }) {
  const { invalidate, size } = useThree();
  useEffect(() => {
    invalidate();
  }, [depsKey, size.width, size.height, invalidate]);
  return null;
}

function RenderStatsLogger({ seatCount }) {
  const { gl, scene } = useThree();
  const loggedKeyRef = useRef('');
  const settleFramesRef = useRef(0);

  useFrame(() => {
    if (!import.meta.env.DEV) return;
    const { calls, triangles } = gl.info.render;
    const key = String(seatCount);
    if (loggedKeyRef.current === key) return;
    if (calls <= 8 || triangles <= 10000) return;

    settleFramesRef.current += 1;
    if (settleFramesRef.current < 3) return;

    loggedKeyRef.current = key;
    const meshEntries = [];
    scene.traverse((obj) => {
      if (!obj.isMesh || !obj.visible || !obj.geometry) return;
      const g = obj.geometry;
      const geoTris = g.index
        ? Math.round(g.index.count / 3)
        : g.attributes.position
          ? Math.round(g.attributes.position.count / 3)
          : 0;
      const count = obj.isInstancedMesh ? obj.count : 1;
      const totalTris = geoTris * count;
      if (totalTris > 0) {
        meshEntries.push({
          name: obj.name || obj.material?.name || (obj.isInstancedMesh ? 'InstancedMesh' : 'Mesh'),
          geoTris,
          count,
          totalTris,
        });
      }
    });
    meshEntries.sort((a, b) => b.totalTris - a.totalTris);
    const topMeshes = meshEntries.slice(0, 5);

    const stats = {
      seats: seatCount,
      calls,
      triangles,
      geometries: gl.info.memory.geometries,
      textures: gl.info.memory.textures,
      topMeshes,
    };
    window.__CGV_3D_STATS__ = stats;
    console.info(
      `[3D Perf] seats=${stats.seats} | calls=${stats.calls} | triangles=${stats.triangles.toLocaleString()} | geometries=${stats.geometries} | textures=${stats.textures}`
    );
  });

  return null;
}

const HoverSeatBadge = memo(function HoverSeatBadge({ isPov, subscribe }) {
  const [hoveredSeat, setHoveredSeat] = useState(null);

  useEffect(() => {
    return subscribe(setHoveredSeat);
  }, [subscribe]);

  if (isPov || !hoveredSeat) return null;

  return (
    <div className="pointer-events-none inline-flex items-center gap-1.5 rounded-full border border-cgv-gold/60 bg-black/85 px-3 py-1.5 text-xs font-bold text-cgv-gold shadow-lg backdrop-blur-md">
      <span>
        Ghế {hoveredSeat.label} • {TIER_LABELS[hoveredSeat.type] || 'VIP'}
      </span>
    </div>
  );
});

const CinemaScene = memo(function CinemaScene({
  movieTitle,
  movieBackdrop = '',
  moviePoster = '',
  moviePosterCandidates = [],
  cinemaName = '',
  roomName = '',
  showtimeText = '',
  showDate = '',
  formatLabel = '2D',
  format,
  formatLayout,
  activeZoneId = 'all',
  zones = [],
  onSelectZone,
  viewMode,
  selectedSeat,
  selectedSeatIds = [],
  povSeat = null,
  onSelectSeat,
  onBackToOverview,
}) {
  const screenImageCandidates = useMemo(() => {
    const raw = [
      CUSTOM_SCREEN_IMAGE,
      movieBackdrop,
      moviePoster,
      ...(Array.isArray(moviePosterCandidates) ? moviePosterCandidates : []),
    ];
    const seen = new Set();
    const out = [];
    for (const item of raw) {
      const url = typeof item === 'string' ? item.trim() : '';
      if (url && !seen.has(url)) {
        seen.add(url);
        out.push(url);
      }
    }
    return out;
  }, [movieBackdrop, moviePoster, moviePosterCandidates]);
  const isMobileViewport =
    typeof window !== 'undefined' && window.matchMedia('(max-width: 767px)').matches;
  const [activePresetId, setActivePresetId] = useState('ceiling');
  const [lightingMode, setLightingMode] = useState('lights-on');
  const [isDraggingPov, setIsDraggingPov] = useState(false);

  const hoverListenerRef = useRef(null);
  const subscribeHover = useCallback((fn) => {
    hoverListenerRef.current = fn;
    return () => {
      if (hoverListenerRef.current === fn) {
        hoverListenerRef.current = null;
      }
    };
  }, []);
  const handleHoverSeat = useCallback((seat) => {
    hoverListenerRef.current?.(seat || null);
  }, []);

  const layout = formatLayout || getStandardAuditoriumLayout();
  const formatConfig = layout.config;
  const activePovSeat = povSeat || selectedSeat;
  const isPov = viewMode === 'pov' && Boolean(activePovSeat);
  const activePreset =
    CAMERA_PRESETS.find((p) => p.id === activePresetId) || CAMERA_PRESETS[0];
  const activeZone =
    activeZoneId && activeZoneId !== 'all'
      ? zones.find((z) => z.id === activeZoneId) || null
      : null;
  const isDenseHall = layout.allSeats.length > 90;

  const effectiveLightingMode = lightingMode;
  const isMovieMode = effectiveLightingMode === 'movie';

  useEffect(() => {
    if (!isPov) {
      setIsDraggingPov(false);
      return undefined;
    }
    const stopDragging = () => setIsDraggingPov(false);
    window.addEventListener('pointerup', stopDragging);
    window.addEventListener('pointercancel', stopDragging);
    return () => {
      window.removeEventListener('pointerup', stopDragging);
      window.removeEventListener('pointercancel', stopDragging);
    };
  }, [isPov]);

  const handleSelectPreset = (presetId) => {
    setActivePresetId(presetId);
    if (isPov) {
      onBackToOverview();
    }
  };

  const handleBackToSelect = () => {
    handleHoverSeat(null);
    setIsDraggingPov(false);
    onBackToOverview();
  };

  const handleSeatPick = useCallback(
    (seat) => {
      if (isPov) return;
      handleHoverSeat(null);
      onSelectSeat(seat);
    },
    [isPov, handleHoverSeat, onSelectSeat]
  );

  const canvasCursor = isPov ? (isDraggingPov ? 'grabbing' : 'grab') : 'default';
  const hideCeiling = !isPov && activePresetId === 'ceiling';
  const invalidationKey = `${layout.allSeats.length}|${activePresetId}|${effectiveLightingMode}|${activeZoneId}|${viewMode}|${selectedSeatIds.join(',')}|${moviePoster}`;

  return (
    <div
      className="relative h-[340px] w-full overflow-hidden rounded-2xl border border-white/10 bg-[#06060A] shadow-2xl sm:h-[430px] lg:h-[480px]"
      style={{ cursor: canvasCursor }}
      onPointerDown={() => {
        if (isPov) setIsDraggingPov(true);
      }}
    >
      <Cinema3DErrorBoundary>
        <Canvas
          frameloop="demand"
          dpr={isMobileViewport ? 1 : [1, 1.5]}
          style={{
            touchAction: isPov ? 'none' : 'pan-y',
            cursor: canvasCursor,
          }}
          camera={{ position: [0, 7.2, 7.1], fov: 58, near: 0.15, far: 100 }}
          gl={{
            antialias: true,
            powerPreference: 'high-performance',
            toneMapping: THREE.ACESFilmicToneMapping,
            toneMappingExposure: 1.12,
          }}
        >
          <color attach="background" args={['#06060A']} />
          <fog
            attach="fog"
            args={[
              '#06060A',
              Math.max(28, Math.round((formatConfig.room.backZ - formatConfig.room.frontZ) * 1.15)),
              Math.max(56, Math.round((formatConfig.room.backZ - formatConfig.room.frontZ) * 2.2)),
            ]}
          />

          <DemandInvalidator depsKey={invalidationKey} />
          {import.meta.env.DEV && (
            <RenderStatsLogger seatCount={layout.allSeats.length} />
          )}

          <TheaterLighting
            lightingMode={effectiveLightingMode}
            formatConfig={formatConfig}
          />

          <CinemaRoom
            movieTitle={movieTitle}
            moviePoster={screenImageCandidates[0] || moviePoster}
            screenImageCandidates={screenImageCandidates}
            cinemaName={cinemaName}
            roomName={roomName}
            showtimeText={showtimeText}
            showDate={showDate}
            formatLabel={formatLabel}
            format={format}
            formatLayout={layout}
            hideCeiling={hideCeiling}
            lightingMode={effectiveLightingMode}
          />
          <SeatGrid
            rows={layout.rows}
            selectedSeatIds={selectedSeatIds}
            onSelectSeat={handleSeatPick}
            showLabels={!isPov}
            onHoverSeat={handleHoverSeat}
            isPov={isPov}
            activeZoneRows={activeZone?.rowLabels || null}
            activeZoneSeatIds={activeZone?.seatIds || null}
            isDenseHall={isDenseHall}
          />
          <CameraController
            viewMode={viewMode}
            selectedSeat={activePovSeat}
            activePresetId={activePresetId}
            activeZone={activeZone}
            targetSeats={activeZone ? activeZone.seats : layout.allSeats}
            formatConfig={formatConfig}
          />
        </Canvas>
      </Cinema3DErrorBoundary>

      {/* Vignette CSS siêu nhẹ thay thế EffectComposer (0 chi phí GPU) */}
      <div
        className="pointer-events-none absolute inset-0 transition-opacity duration-500"
        style={{
          background: isMovieMode
            ? 'radial-gradient(circle at center, transparent 54%, rgba(0,0,0,0.42) 100%)'
            : 'radial-gradient(circle at center, transparent 62%, rgba(0,0,0,0.22) 100%)',
        }}
      />

      {/* HUD phía trên */}
      <div className="pointer-events-none absolute inset-x-3 top-3 flex flex-wrap items-start justify-between gap-2">
        <div className="flex max-w-full flex-wrap items-center gap-2">
          <div className="pointer-events-auto inline-flex items-center gap-1 rounded-2xl border border-white/15 bg-black/75 p-1 shadow-xl backdrop-blur-md">
            <button
              type="button"
              aria-pressed={lightingMode === 'lights-on'}
              onClick={() => setLightingMode('lights-on')}
              className={`inline-flex items-center gap-1.5 rounded-xl px-2.5 py-1.5 text-xs font-bold transition active:scale-95 ${
                lightingMode === 'lights-on'
                  ? 'bg-amber-400 text-black shadow-sm'
                  : 'text-zinc-300 hover:bg-white/10 hover:text-white'
              }`}
            >
              <Sun className="h-3.5 w-3.5" />
              <span>Đèn sáng</span>
            </button>
            <button
              type="button"
              aria-pressed={lightingMode === 'movie'}
              onClick={() => setLightingMode('movie')}
              className={`inline-flex items-center gap-1.5 rounded-xl px-2.5 py-1.5 text-xs font-bold transition active:scale-95 ${
                lightingMode === 'movie'
                  ? 'bg-gradient-to-r from-cgv-red to-rose-600 text-white shadow-sm ring-1 ring-cgv-gold/50'
                  : 'text-zinc-300 hover:bg-white/10 hover:text-white'
              }`}
            >
              <Film className="h-3.5 w-3.5" />
              <span>Chiếu phim</span>
            </button>
          </div>

          <HoverSeatBadge isPov={isPov} subscribe={subscribeHover} />
        </div>

        <div className="pointer-events-auto flex flex-wrap items-center justify-end gap-2">
          {!isPov && (
            <div className="inline-flex items-center gap-1 rounded-2xl border border-white/15 bg-black/75 p-1 shadow-xl backdrop-blur-md">
              <span className="hidden items-center gap-1 pl-2 pr-1 text-[11px] font-semibold text-zinc-400 sm:inline-flex">
                <Camera className="h-3.5 w-3.5 text-cgv-gold" />
              </span>
              {CAMERA_PRESETS.map((preset) => {
                const isActive = activePresetId === preset.id;
                return (
                  <button
                    key={preset.id}
                    type="button"
                    aria-pressed={isActive}
                    onClick={() => handleSelectPreset(preset.id)}
                    className={`rounded-xl px-3 py-1.5 text-xs font-bold transition active:scale-95 ${
                      isActive
                        ? 'bg-gradient-to-r from-cgv-red to-rose-600 text-white shadow-md shadow-cgv-red/30 ring-1 ring-cgv-gold/50'
                        : 'text-zinc-300 hover:bg-white/10 hover:text-white'
                    }`}
                  >
                    {preset.label}
                  </button>
                );
              })}
            </div>
          )}
        </div>
      </div>

      {/* HUD phía dưới */}
      {isPov ? (
        <div className="pointer-events-none absolute inset-x-3 bottom-3 flex justify-center">
          <div className="pointer-events-auto inline-flex items-center gap-2.5 rounded-full border border-white/15 bg-black/75 py-1.5 pl-4 pr-1.5 text-xs text-white shadow-xl backdrop-blur-md">
            <span className="font-semibold">
              Ghế <strong className="text-cgv-gold">{activePovSeat.label}</strong> •{' '}
              {TIER_LABELS[activePovSeat.type] || 'VIP'}
            </span>
            <span className="h-3.5 w-px bg-white/20" />
            <button
              type="button"
              onClick={handleBackToSelect}
              className="inline-flex items-center gap-1.5 rounded-full bg-cgv-gold px-3 py-1 text-xs font-extrabold text-black transition hover:brightness-110 active:scale-95"
            >
              <RefreshCw className="h-3 w-3" />
              <span>Đổi ghế</span>
            </button>
          </div>
        </div>
      ) : (
        <div className="pointer-events-none absolute inset-x-3 bottom-3 flex flex-col items-start gap-1.5">
          {zones.length > 0 && (
            <div className="pointer-events-auto inline-flex max-w-full items-center gap-1 overflow-x-auto rounded-2xl border border-white/15 bg-black/75 p-1 shadow-xl backdrop-blur-md">
              <button
                type="button"
                aria-pressed={!activeZone}
                onClick={() => onSelectZone?.('all')}
                className={`shrink-0 rounded-xl px-2.5 py-1 text-[11px] font-bold transition active:scale-95 ${
                  !activeZone
                    ? 'bg-cgv-gold text-black shadow-sm'
                    : 'text-zinc-300 hover:bg-white/10 hover:text-white'
                }`}
              >
                Toàn phòng
              </button>
              {zones.map((z) => {
                const isZoneOn = activeZone?.id === z.id;
                return (
                  <button
                    key={z.id}
                    type="button"
                    aria-pressed={isZoneOn}
                    onClick={() => onSelectZone?.(z.id)}
                    className={`shrink-0 rounded-xl px-2.5 py-1 text-[11px] font-bold transition active:scale-95 ${
                      isZoneOn
                        ? 'bg-cgv-gold text-black shadow-sm'
                        : 'text-zinc-300 hover:bg-white/10 hover:text-white'
                    }`}
                  >
                    {z.shortLabel || z.title}
                  </button>
                );
              })}
            </div>
          )}
        </div>
      )}
    </div>
  );
});

export default CinemaScene;
