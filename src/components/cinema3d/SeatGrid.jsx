import React, {
  forwardRef,
  memo,
  Suspense,
  useCallback,
  useEffect,
  useImperativeHandle,
  useLayoutEffect,
  useMemo,
  useRef,
} from 'react';
import * as THREE from 'three';
import { useThree } from '@react-three/fiber';
import { useGLTF } from '@react-three/drei';
import { mergeGeometries } from 'three/examples/jsm/utils/BufferGeometryUtils.js';
import { AUDITORIUM_ROWS } from '../../data/cinemaData';
import SweetboxBooths from './SweetboxBooths';
import {
  createHollowCupholderGeometry,
  createSoftFeltWeaveTexture256,
} from './cinemaAssets';

const SEAT_MODEL_PATH = '/models/seat.glb';
useGLTF.preload(SEAT_MODEL_PATH);
const EMPTY_ARRAY = [];

// Kích thước chuẩn hóa tối đa cho 1 ghế đơn (khớp khoảng cách ghế 0.96m, bậc thang 1.28m)
const TARGET_MAX_WIDTH = 0.86;
const TARGET_MAX_HEIGHT = 1.12;
const TARGET_MAX_DEPTH = 0.82;

// Màu tint nhẹ theo khu vực & trạng thái (giữ nguyên texture/vật liệu gốc của seat.glb)
const INSTANCE_TINTS = {
  standard: new THREE.Color('#cfc4c4'),
  vip: new THREE.Color('#ffffff'),
  sweetbox: new THREE.Color('#cfc4c4'),
  dimmed: new THREE.Color('#8c8288'),
  hover: new THREE.Color('#fff2cc'),
  selected: new THREE.Color('#ffe082'),
  sold: new THREE.Color('#3a3c45'),
  holding: new THREE.Color('#9c5e24'),
};

const LABEL_BORDER_COLORS = {
  standard: '#CBD5E1',
  vip: '#F5B73B',
  sweetbox: '#CBD5E1',
};

function drawAtlasMaskCell(ctx, x, y, w, h, label, seatType) {
  ctx.save();
  ctx.translate(x, y);

  // R = pill interior mask, B = border mask, G = text glyph mask
  ctx.fillStyle = 'rgb(255, 0, 0)';
  ctx.beginPath();
  ctx.roundRect(3, 3, w - 6, h - 6, 8);
  ctx.fill();

  ctx.strokeStyle = 'rgb(0, 0, 255)';
  ctx.lineWidth = 2.5;
  ctx.stroke();

  ctx.fillStyle = 'rgb(255, 255, 0)';
  ctx.font = seatType === 'sweetbox' ? '800 18px sans-serif' : '800 20px sans-serif';
  ctx.textAlign = 'center';
  ctx.textBaseline = 'middle';
  ctx.fillText(label, w / 2, h / 2 + 1, w - 12);
  ctx.restore();
}

const SeatNumberSprites = memo(
  forwardRef(function SeatNumberSprites(
    {
      rows,
      selectedSeatIds = EMPTY_ARRAY,
      activeZoneRows,
      activeZoneSeatIds = null,
      isDenseHall,
      visible = true,
      onHoverSeatIndex,
      onSelectSeat,
    },
    ref
  ) {
    const { camera, invalidate } = useThree();
    const meshRef = useRef(null);
    const hoveredIdRef = useRef(null);
    const pointerDownPosRef = useRef({ x: 0, y: 0 });
    const scratchRayRef = useRef(new THREE.Vector3());
    const scratchMvRef = useRef(new THREE.Vector3());

    const seats = useMemo(() => rows.flatMap((r) => r.seats), [rows]);
    const seatIndexMap = useMemo(() => {
      const m = new Map();
      seats.forEach((s, i) => m.set(s.id, i));
      return m;
    }, [seats]);

    const anchorsRef = useRef(new Float32Array(0));
    const scalesRef = useRef(new Float32Array(0));

    const selectedSet = useMemo(() => new Set(selectedSeatIds), [selectedSeatIds]);
    const zoneRowSet = useMemo(
      () => (activeZoneRows && activeZoneRows.length > 0 ? new Set(activeZoneRows) : null),
      [activeZoneRows]
    );
    const zoneSeatSet = useMemo(
      () => (activeZoneSeatIds && activeZoneSeatIds.length > 0 ? new Set(activeZoneSeatIds) : null),
      [activeZoneSeatIds]
    );

    const atlasData = useMemo(() => {
      if (seats.length === 0) return null;
      const cellW = 104;
      const cellH = 42;
      const cols = Math.min(19, Math.max(1, Math.floor(2048 / cellW)));
      const atlasRows = Math.ceil(seats.length / cols);
      const canvas = document.createElement('canvas');
      canvas.width = cols * cellW;
      canvas.height = atlasRows * cellH;
      const ctx = canvas.getContext('2d');
      ctx.clearRect(0, 0, canvas.width, canvas.height);

      const uSize = 1 / cols;
      const vSize = 1 / atlasRows;

      const uvList = seats.map((seat, idx) => {
        const col = idx % cols;
        const row = Math.floor(idx / cols);
        drawAtlasMaskCell(ctx, col * cellW, row * cellH, cellW, cellH, seat.label, seat.type);
        return [col / cols, 1.0 - (row + 1) / atlasRows, uSize, vSize];
      });

      const texture = new THREE.CanvasTexture(canvas);
      texture.colorSpace = THREE.NoColorSpace;
      texture.minFilter = THREE.LinearFilter;
      texture.magFilter = THREE.LinearFilter;
      texture.needsUpdate = true;

      const geometry = new THREE.PlaneGeometry(1, 1);
      const scaleAttr = new THREE.InstancedBufferAttribute(new Float32Array(seats.length * 2), 2);
      const uvAttr = new THREE.InstancedBufferAttribute(new Float32Array(seats.length * 4), 4);
      const stateAttr = new THREE.InstancedBufferAttribute(new Float32Array(seats.length), 1);
      geometry.setAttribute('aScale', scaleAttr);
      geometry.setAttribute('aUvRect', uvAttr);
      geometry.setAttribute('aState', stateAttr);

      for (let i = 0; i < seats.length; i++) {
        const uv = uvList[i];
        uvAttr.setXYZW(i, uv[0], uv[1], uv[2], uv[3]);
      }
      uvAttr.needsUpdate = true;

      const material = new THREE.ShaderMaterial({
        uniforms: { uMap: { value: texture } },
        vertexShader: `
          attribute vec2 aScale;
          attribute vec4 aUvRect;
          attribute float aState;
          varying vec2 vUv;
          varying float vState;
          void main() {
            vUv = vec2(aUvRect.x + uv.x * aUvRect.z, aUvRect.y + uv.y * aUvRect.w);
            vState = aState;
            vec4 mvPosition = viewMatrix * modelMatrix * instanceMatrix * vec4(0.0, 0.0, 0.0, 1.0);
            mvPosition.xy += position.xy * aScale;
            gl_Position = projectionMatrix * mvPosition;
          }
        `,
        fragmentShader: `
          uniform sampler2D uMap;
          varying vec2 vUv;
          varying float vState;
          void main() {
            vec4 mask = texture2D(uMap, vUv);
            if (mask.a < 0.04) discard;

            vec3 bg = vec3(0.035, 0.035, 0.059);
            float bgAlpha = 0.88;
            vec3 borderCol = vec3(0.796, 0.835, 0.882);
            vec3 textCol = vec3(1.0, 1.0, 1.0);

            if (vState > 0.5 && vState < 1.5) {
              // VIP normal
              borderCol = vec3(0.961, 0.718, 0.231);
            } else if (vState >= 1.5 && vState < 2.5) {
              // Hover / Selected
              bg = vec3(0.980, 0.800, 0.082);
              bgAlpha = 0.98;
              borderCol = vec3(0.996, 0.941, 0.541);
              textCol = vec3(0.035, 0.035, 0.055);
            } else if (vState >= 2.5 && vState < 3.5) {
              // Sold
              bg = vec3(0.094, 0.094, 0.118);
              bgAlpha = 0.82;
              borderCol = vec3(0.278, 0.333, 0.412);
              textCol = vec3(0.392, 0.455, 0.545);
            } else if (vState >= 3.5) {
              // Holding
              bg = vec3(0.486, 0.176, 0.071);
              bgAlpha = 0.88;
              borderCol = vec3(0.961, 0.620, 0.043);
              textCol = vec3(0.992, 0.902, 0.541);
            }

            vec3 col = mix(bg, borderCol, clamp(mask.b, 0.0, 1.0));
            col = mix(col, textCol, clamp(mask.g, 0.0, 1.0));
            float outAlpha = mask.a * mix(bgAlpha, 1.0, max(mask.b, mask.g));
            gl_FragColor = vec4(col, outAlpha);
            #include <colorspace_fragment>
          }
        `,
        transparent: true,
        depthTest: false,
        depthWrite: false,
      });

      return { texture, geometry, material, scaleAttr, uvAttr, stateAttr };
    }, [seats]);

    useEffect(() => {
      if (!atlasData) return undefined;
      return () => {
        atlasData.texture.dispose();
        atlasData.geometry.dispose();
        atlasData.material.dispose();
      };
    }, [atlasData]);

    const getBaseScaleForSeat = (seat) => {
      const inZone = zoneSeatSet
        ? zoneSeatSet.has(seat.id)
        : zoneRowSet
          ? zoneRowSet.has(seat.row)
          : true;
      if (!inZone || !visible) {
        return [0, 0];
      }
      if (seat.type === 'sweetbox') {
        return [0.78, 0.25];
      }
      return !zoneRowSet && !zoneSeatSet && isDenseHall ? [0.35, 0.165] : [0.46, 0.22];
    };

    const resolveStateValue = (seat, isHovered) => {
      const status = seat.status || 'available';
      if (status === 'sold') return 3;
      if (status === 'holding') return 4;
      if (selectedSet.has(seat.id) || isHovered) return 2;
      return seat.type === 'vip' ? 1 : 0;
    };

    const applyLabelStateForIndex = (idx, hoverId) => {
      if (!atlasData) return;
      const seat = seats[idx];
      if (!seat) return;
      const isAvailable = (seat.status || 'available') === 'available';
      const isHovered = isAvailable && seat.id === hoverId;
      atlasData.stateAttr.setX(idx, resolveStateValue(seat, isHovered));

      const [bw, bh] = getBaseScaleForSeat(seat);
      const zoom = isHovered && bw > 0 ? 1.14 : 1;
      const sw = bw * zoom;
      const sh = bh * zoom;
      atlasData.scaleAttr.setXY(idx, sw, sh);
      if (scalesRef.current.length >= idx * 2 + 2) {
        scalesRef.current[idx * 2] = bw;
        scalesRef.current[idx * 2 + 1] = bh;
      }
    };

    useImperativeHandle(
      ref,
      () => ({
        setHoveredSeatId(nextId) {
          const prevId = hoveredIdRef.current;
          if (prevId === nextId || !atlasData) return;
          hoveredIdRef.current = nextId;

          const prevIdx = prevId ? seatIndexMap.get(prevId) : undefined;
          const nextIdx = nextId ? seatIndexMap.get(nextId) : undefined;
          if (prevIdx !== undefined) applyLabelStateForIndex(prevIdx, nextId);
          if (nextIdx !== undefined) applyLabelStateForIndex(nextIdx, nextId);
          if (prevIdx !== undefined || nextIdx !== undefined) {
            atlasData.stateAttr.needsUpdate = true;
            atlasData.scaleAttr.needsUpdate = true;
            invalidate();
          }
        },
      }),
      [atlasData, seatIndexMap, seats, selectedSet, zoneRowSet, zoneSeatSet, isDenseHall, visible, invalidate]
    );

    // Gắn raycast billboard siêu nhẹ trực tiếp lên InstancedMesh nút số ghế (0 DOM reflow)
    useLayoutEffect(() => {
      const mesh = meshRef.current;
      if (!mesh) return undefined;

      mesh.raycast = (raycaster, intersects) => {
        if (!visible || seats.length === 0) return;
        const activeCam = raycaster.camera || camera;
        if (!activeCam) return;

        activeCam.updateMatrixWorld();
        const invView = activeCam.matrixWorldInverse;
        const P = activeCam.projectionMatrix.elements;
        const rayPt = scratchRayRef.current
          .copy(raycaster.ray.origin)
          .addScaledVector(raycaster.ray.direction, 10)
          .project(activeCam);
        const ndcX = rayPt.x;
        const ndcY = rayPt.y;

        const anchors = anchorsRef.current;
        const scales = scalesRef.current;
        const mv = scratchMvRef.current;
        let bestIdx = -1;
        let bestScore = Infinity;
        let bestDist = Infinity;

        for (let i = 0; i < seats.length; i++) {
          const sw = scales[i * 2];
          const sh = scales[i * 2 + 1];
          if (sw <= 0 || sh <= 0) continue;

          mv.set(anchors[i * 3], anchors[i * 3 + 1], anchors[i * 3 + 2]).applyMatrix4(invView);
          if (mv.z >= -activeCam.near) continue;

          const invZ = 1 / -mv.z;
          const cx = (P[0] * mv.x + P[8] * mv.z) * invZ;
          const cy = (P[5] * mv.y + P[9] * mv.z) * invZ;
          const hx = sw * 0.54 * P[0] * invZ;
          const hy = sh * 0.54 * P[5] * invZ;
          if (hx <= 0 || hy <= 0) continue;

          const dx = (ndcX - cx) / hx;
          const dy = (ndcY - cy) / hy;
          if (Math.abs(dx) <= 1 && Math.abs(dy) <= 1) {
            const score = dx * dx + dy * dy;
            if (score < bestScore) {
              bestScore = score;
              bestIdx = i;
              bestDist = -mv.z;
            }
          }
        }

        if (bestIdx >= 0) {
          intersects.push({
            distance: bestDist,
            point: new THREE.Vector3(
              anchors[bestIdx * 3],
              anchors[bestIdx * 3 + 1],
              anchors[bestIdx * 3 + 2]
            ),
            object: mesh,
            instanceId: bestIdx,
          });
        }
      };

      return () => {
        mesh.raycast = () => null;
      };
    }, [seats.length, visible, camera]);

    useLayoutEffect(() => {
      const mesh = meshRef.current;
      if (!mesh || !atlasData || seats.length === 0) return;
      const anchors = new Float32Array(seats.length * 3);
      if (scalesRef.current.length !== seats.length * 2) {
        scalesRef.current = new Float32Array(seats.length * 2);
      }
      const dummy = new THREE.Object3D();
      for (let i = 0; i < seats.length; i++) {
        const seat = seats[i];
        const isSweetbox = seat.type === 'sweetbox';
        const ay = seat.y + (isSweetbox ? 1.34 : 1.24);
        anchors[i * 3] = seat.x;
        anchors[i * 3 + 1] = ay;
        anchors[i * 3 + 2] = seat.z;
        dummy.position.set(seat.x, ay, seat.z);
        dummy.rotation.set(0, 0, 0);
        dummy.scale.set(1, 1, 1);
        dummy.updateMatrix();
        mesh.setMatrixAt(i, dummy.matrix);
      }
      anchorsRef.current = anchors;
      mesh.instanceMatrix.needsUpdate = true;
      mesh.computeBoundingSphere();
      invalidate();
    }, [seats, atlasData, invalidate]);

    useLayoutEffect(() => {
      if (!atlasData || seats.length === 0) return;
      if (scalesRef.current.length !== seats.length * 2) {
        scalesRef.current = new Float32Array(seats.length * 2);
      }
      for (let i = 0; i < seats.length; i++) {
        applyLabelStateForIndex(i, hoveredIdRef.current);
      }
      atlasData.scaleAttr.needsUpdate = true;
      atlasData.stateAttr.needsUpdate = true;
      invalidate();
    }, [seats, atlasData, zoneRowSet, zoneSeatSet, isDenseHall, selectedSet, visible, invalidate]);

    if (!atlasData || seats.length === 0) return null;

    return (
      <instancedMesh
        ref={meshRef}
        visible={visible}
        frustumCulled={false}
        castShadow={false}
        receiveShadow={false}
        renderOrder={6}
        onPointerDown={
          visible
            ? (e) => {
                pointerDownPosRef.current = { x: e.clientX, y: e.clientY };
              }
            : undefined
        }
        onPointerMove={
          visible
            ? (e) => {
                e.stopPropagation();
                if (e.instanceId !== undefined) {
                  const seat = seats[e.instanceId] || null;
                  onHoverSeatIndex?.(seat);
                }
              }
            : undefined
        }
        onPointerOut={
          visible
            ? () => {
                onHoverSeatIndex?.(null);
              }
            : undefined
        }
        onClick={
          visible
            ? (e) => {
                e.stopPropagation();
                const dx = Math.abs(e.clientX - pointerDownPosRef.current.x);
                const dy = Math.abs(e.clientY - pointerDownPosRef.current.y);
                if (dx >= 6 || dy >= 6 || e.instanceId === undefined) return;
                const target = seats[e.instanceId];
                if (!target || target.status === 'sold' || target.status === 'holding') return;
                onSelectSeat?.(target);
              }
            : undefined
        }
        args={[atlasData.geometry, atlasData.material, seats.length]}
      />
    );
  })
);

function SeatLoadingFallback({ rows }) {
  const meshRef = useRef(null);
  const allSeats = useMemo(() => rows.flatMap((r) => r.seats), [rows]);
  const boxGeo = useMemo(() => new THREE.BoxGeometry(0.62, 0.75, 0.56), []);
  const boxMat = useMemo(
    () => new THREE.MeshStandardMaterial({ color: '#45121B', roughness: 0.8 }),
    []
  );

  useLayoutEffect(() => {
    const mesh = meshRef.current;
    if (!mesh) return;
    const dummy = new THREE.Object3D();
    allSeats.forEach((s, i) => {
      dummy.position.set(s.x, s.y + 0.38, s.z);
      dummy.scale.set(s.type === 'sweetbox' ? 2.1 : 1, 1, 1);
      dummy.updateMatrix();
      mesh.setMatrixAt(i, dummy.matrix);
    });
    mesh.instanceMatrix.needsUpdate = true;
  }, [allSeats]);

  useEffect(() => {
    return () => {
      boxGeo.dispose();
      boxMat.dispose();
    };
  }, [boxGeo, boxMat]);

  return (
    <instancedMesh
      ref={meshRef}
      castShadow={false}
      receiveShadow={false}
      raycast={() => null}
      args={[boxGeo, boxMat, allSeats.length]}
    />
  );
}

// Render 1 nhóm mesh đã gộp theo material gốc của seat.glb bằng InstancedMesh
const GlbPartInstances = memo(
  forwardRef(function GlbPartInstances(
    { part, chairInstances, selectedSeatIds = EMPTY_ARRAY, activeZoneRows, activeZoneSeatIds = null },
    ref
  ) {
    const { invalidate } = useThree();
    const meshRef = useRef(null);
    const hoveredIdRef = useRef(null);

    const chairIndexMap = useMemo(() => {
      const m = new Map();
      chairInstances.forEach((c, idx) => m.set(c.seat.id, idx));
      return m;
    }, [chairInstances]);

    const selectedSet = useMemo(() => new Set(selectedSeatIds), [selectedSeatIds]);
    const zoneRowSet = useMemo(
      () => (activeZoneRows && activeZoneRows.length > 0 ? new Set(activeZoneRows) : null),
      [activeZoneRows]
    );
    const zoneSeatSet = useMemo(
      () => (activeZoneSeatIds && activeZoneSeatIds.length > 0 ? new Set(activeZoneSeatIds) : null),
      [activeZoneSeatIds]
    );

    const resolveTint = (seat, hoverId) => {
      const status = seat.status || 'available';
      if (status === 'sold') return INSTANCE_TINTS.sold;
      if (status === 'holding') return INSTANCE_TINTS.holding;
      if (zoneSeatSet ? !zoneSeatSet.has(seat.id) : zoneRowSet && !zoneRowSet.has(seat.row)) {
        return INSTANCE_TINTS.dimmed;
      }
      if (selectedSet.has(seat.id)) return INSTANCE_TINTS.selected;
      if (seat.id === hoverId) return INSTANCE_TINTS.hover;
      return INSTANCE_TINTS[seat.type] || INSTANCE_TINTS.standard;
    };

    useImperativeHandle(
      ref,
      () => ({
        setHoveredSeatId(nextId) {
          const prevId = hoveredIdRef.current;
          const mesh = meshRef.current;
          if (prevId === nextId || !mesh) return;
          hoveredIdRef.current = nextId;

          const prevIdx = prevId ? chairIndexMap.get(prevId) : undefined;
          const nextIdx = nextId ? chairIndexMap.get(nextId) : undefined;
          if (prevIdx !== undefined) {
            mesh.setColorAt(prevIdx, resolveTint(chairInstances[prevIdx].seat, nextId));
          }
          if (nextIdx !== undefined) {
            mesh.setColorAt(nextIdx, resolveTint(chairInstances[nextIdx].seat, nextId));
          }
          if ((prevIdx !== undefined || nextIdx !== undefined) && mesh.instanceColor) {
            mesh.instanceColor.needsUpdate = true;
          }
        },
      }),
      [chairIndexMap, chairInstances, selectedSet, zoneRowSet, zoneSeatSet]
    );

    useLayoutEffect(() => {
      const mesh = meshRef.current;
      if (!mesh || chairInstances.length === 0) return;

      const translateMat = new THREE.Matrix4();
      const finalMat = new THREE.Matrix4();

      for (let i = 0; i < chairInstances.length; i++) {
        const chair = chairInstances[i];
        translateMat.makeTranslation(chair.x, chair.y, chair.z);
        finalMat.multiplyMatrices(translateMat, part.localMatrix);
        mesh.setMatrixAt(i, finalMat);
      }

      mesh.instanceMatrix.needsUpdate = true;
      mesh.computeBoundingSphere();
      invalidate();
    }, [part, chairInstances, invalidate]);

    useLayoutEffect(() => {
      const mesh = meshRef.current;
      if (!mesh || chairInstances.length === 0) return;

      for (let i = 0; i < chairInstances.length; i++) {
        mesh.setColorAt(i, resolveTint(chairInstances[i].seat, hoveredIdRef.current));
      }

      if (mesh.instanceColor) {
        mesh.instanceColor.needsUpdate = true;
      }
      invalidate();
    }, [chairInstances, selectedSet, zoneRowSet, zoneSeatSet, invalidate]);

    return (
      <instancedMesh
        ref={meshRef}
        frustumCulled={false}
        castShadow={false}
        receiveShadow={false}
        raycast={() => null}
        args={[part.geometry, part.material, chairInstances.length]}
      />
    );
  })
);

const SKIRT_COLORS = {
  standard: new THREE.Color('#8e151d'),
  vip: new THREE.Color('#aa1720'),
  sweetbox: new THREE.Color('#8e151d'),
  dimmed: new THREE.Color('#4a1c22'),
  hover: new THREE.Color('#d89c36'),
  selected: new THREE.Color('#e2b23f'),
  sold: new THREE.Color('#2a2c34'),
  holding: new THREE.Color('#8d5220'),
};

function mergeNormalizedSeatParts(parts) {
  const normalized = parts.map((p) => {
    const g = p.index ? p.toNonIndexed() : p.clone();
    if (!g.attributes.normal) g.computeVertexNormals();
    for (const attr of Object.keys(g.attributes)) {
      if (attr !== 'position' && attr !== 'normal' && attr !== 'uv') {
        g.deleteAttribute(attr);
      }
    }
    return g;
  });
  const merged = mergeGeometries(normalized, false);
  normalized.forEach((g) => g.dispose());
  parts.forEach((g) => g.dispose());
  if (merged) merged.computeVertexNormals();
  return merged;
}

function createSingleArmrestSkirtGeometry() {
  const shape = new THREE.Shape();
  shape.moveTo(-0.165, 0.095);
  shape.lineTo(0.228, 0.095);
  shape.lineTo(0.228, 0.686);
  shape.lineTo(-0.208, 0.686);
  shape.lineTo(-0.212, 0.24);
  shape.quadraticCurveTo(-0.212, 0.095, -0.165, 0.095);
  shape.closePath();

  const skirt = new THREE.ExtrudeGeometry(shape, {
    depth: 0.032,
    bevelEnabled: true,
    bevelThickness: 0.007,
    bevelSize: 0.007,
    bevelSegments: 2,
    curveSegments: 8,
  });
  skirt.translate(0, 0, -0.016);
  skirt.rotateY(-Math.PI / 2);
  skirt.computeVertexNormals();

  const left = skirt.clone().translate(-0.3055, 0, 0);
  const right = skirt.clone().translate(0.3055, 0, 0);
  skirt.dispose();

  return mergeNormalizedSeatParts([left, right]);
}

function createSingleCupholderGeometry() {
  const cup = createHollowCupholderGeometry({
    radialSegments: 18,
    outerRadius: 0.0345,
    outerBottomRadius: 0.028,
    rimRadius: 0.0385,
    innerTopRadius: 0.031,
    innerBottomRadius: 0.0245,
    depth: 0.076,
    rimHeight: 0.006,
  });
  const tab = new THREE.BoxGeometry(0.052, 0.022, 0.014);

  const parts = [
    cup.clone().translate(-0.3055, 0.713, -0.266),
    cup.clone().translate(0.3055, 0.713, -0.266),
    tab.clone().translate(-0.3055, 0.706, -0.226),
    tab.clone().translate(0.3055, 0.706, -0.226),
  ];

  cup.dispose();
  tab.dispose();
  return mergeNormalizedSeatParts(parts);
}

const SingleArmrestSkirtInstances = memo(
  forwardRef(function SingleArmrestSkirtInstances(
    {
      chairInstances,
      selectedSeatIds = EMPTY_ARRAY,
      activeZoneRows,
      activeZoneSeatIds = null,
      feltWeaveTex = null,
    },
    ref
  ) {
    const { invalidate } = useThree();
    const meshRef = useRef(null);
    const hoveredIdRef = useRef(null);

    const geometry = useMemo(() => createSingleArmrestSkirtGeometry(), []);
    const material = useMemo(
      () =>
        new THREE.MeshStandardMaterial({
          color: '#ffffff',
          roughness: 0.92,
          metalness: 0.02,
          bumpMap: feltWeaveTex,
          bumpScale: 0.011,
          roughnessMap: feltWeaveTex,
          flatShading: false,
        }),
      [feltWeaveTex]
    );

    useEffect(() => {
      return () => {
        geometry?.dispose();
        material.dispose();
      };
    }, [geometry, material]);

    const chairIndexMap = useMemo(() => {
      const m = new Map();
      chairInstances.forEach((c, idx) => m.set(c.seat.id, idx));
      return m;
    }, [chairInstances]);

    const selectedSet = useMemo(() => new Set(selectedSeatIds), [selectedSeatIds]);
    const zoneRowSet = useMemo(
      () => (activeZoneRows && activeZoneRows.length > 0 ? new Set(activeZoneRows) : null),
      [activeZoneRows]
    );
    const zoneSeatSet = useMemo(
      () => (activeZoneSeatIds && activeZoneSeatIds.length > 0 ? new Set(activeZoneSeatIds) : null),
      [activeZoneSeatIds]
    );

    const resolveSkirtColor = (seat, hoverId) => {
      const status = seat.status || 'available';
      if (status === 'sold') return SKIRT_COLORS.sold;
      if (status === 'holding') return SKIRT_COLORS.holding;
      if (zoneSeatSet ? !zoneSeatSet.has(seat.id) : zoneRowSet && !zoneRowSet.has(seat.row)) {
        return SKIRT_COLORS.dimmed;
      }
      if (selectedSet.has(seat.id)) return SKIRT_COLORS.selected;
      if (seat.id === hoverId) return SKIRT_COLORS.hover;
      return SKIRT_COLORS[seat.type] || SKIRT_COLORS.standard;
    };

    useImperativeHandle(
      ref,
      () => ({
        setHoveredSeatId(nextId) {
          const prevId = hoveredIdRef.current;
          const mesh = meshRef.current;
          if (prevId === nextId || !mesh) return;
          hoveredIdRef.current = nextId;

          const prevIdx = prevId ? chairIndexMap.get(prevId) : undefined;
          const nextIdx = nextId ? chairIndexMap.get(nextId) : undefined;
          if (prevIdx !== undefined) {
            mesh.setColorAt(prevIdx, resolveSkirtColor(chairInstances[prevIdx].seat, nextId));
          }
          if (nextIdx !== undefined) {
            mesh.setColorAt(nextIdx, resolveSkirtColor(chairInstances[nextIdx].seat, nextId));
          }
          if ((prevIdx !== undefined || nextIdx !== undefined) && mesh.instanceColor) {
            mesh.instanceColor.needsUpdate = true;
          }
        },
      }),
      [chairIndexMap, chairInstances, selectedSet, zoneRowSet, zoneSeatSet]
    );

    useLayoutEffect(() => {
      const mesh = meshRef.current;
      if (!mesh || chairInstances.length === 0) return;
      const mat = new THREE.Matrix4();
      for (let i = 0; i < chairInstances.length; i++) {
        const chair = chairInstances[i];
        mat.makeTranslation(chair.x, chair.y, chair.z);
        mesh.setMatrixAt(i, mat);
      }
      mesh.instanceMatrix.needsUpdate = true;
      mesh.computeBoundingSphere();
      invalidate();
    }, [chairInstances, invalidate]);

    useLayoutEffect(() => {
      const mesh = meshRef.current;
      if (!mesh || chairInstances.length === 0) return;
      for (let i = 0; i < chairInstances.length; i++) {
        mesh.setColorAt(i, resolveSkirtColor(chairInstances[i].seat, hoveredIdRef.current));
      }
      if (mesh.instanceColor) {
        mesh.instanceColor.needsUpdate = true;
      }
      invalidate();
    }, [chairInstances, selectedSet, zoneRowSet, zoneSeatSet, material, invalidate]);

    if (!geometry || chairInstances.length === 0) return null;

    return (
      <instancedMesh
        ref={meshRef}
        frustumCulled={false}
        castShadow={false}
        receiveShadow={false}
        raycast={() => null}
        args={[geometry, material, chairInstances.length]}
      />
    );
  })
);

const SingleCupholderInstances = memo(function SingleCupholderInstances({ chairInstances }) {
  const { invalidate } = useThree();
  const meshRef = useRef(null);

  const geometry = useMemo(() => createSingleCupholderGeometry(), []);
  const material = useMemo(
    () =>
      new THREE.MeshStandardMaterial({
        color: '#14151c',
        roughness: 0.35,
        metalness: 0.18,
        flatShading: false,
      }),
    []
  );

  useEffect(() => {
    return () => {
      geometry?.dispose();
      material.dispose();
    };
  }, [geometry, material]);

  useLayoutEffect(() => {
    const mesh = meshRef.current;
    if (!mesh || chairInstances.length === 0) return;
    const mat = new THREE.Matrix4();
    for (let i = 0; i < chairInstances.length; i++) {
      const chair = chairInstances[i];
      mat.makeTranslation(chair.x, chair.y, chair.z);
      mesh.setMatrixAt(i, mat);
    }
    mesh.instanceMatrix.needsUpdate = true;
    mesh.computeBoundingSphere();
    invalidate();
  }, [chairInstances, invalidate]);

  if (!geometry || chairInstances.length === 0) return null;

  return (
    <instancedMesh
      ref={meshRef}
      frustumCulled={false}
      castShadow={false}
      receiveShadow={false}
      raycast={() => null}
      args={[geometry, material, chairInstances.length]}
    />
  );
});

function GlbSeatInstances({
  rows,
  selectedSeatIds = EMPTY_ARRAY,
  onSelectSeat,
  showLabels,
  onHoverSeat,
  isPov,
  activeZoneRows,
  activeZoneSeatIds = null,
  isDenseHall,
}) {
  const { invalidate } = useThree();
  const { scene } = useGLTF(SEAT_MODEL_PATH);
  const hoveredSeatRef = useRef(null);
  const pendingHoverRef = useRef(null);
  const hoverRafRef = useRef(0);
  const partRefs = useRef([]);
  const skirtRef = useRef(null);
  const sweetboxRef = useRef(null);
  const labelAtlasRef = useRef(null);

  const feltWeaveTex = useMemo(() => createSoftFeltWeaveTexture256(), []);
  useEffect(() => () => feltWeaveTex.dispose(), [feltWeaveTex]);

  const flushHoverImperative = (nextSeat) => {
    const nextId = nextSeat?.id || null;
    if (hoveredSeatRef.current?.id === nextId) return;
    hoveredSeatRef.current = nextSeat || null;

    partRefs.current.forEach((p) => p?.setHoveredSeatId?.(nextId));
    skirtRef.current?.setHoveredSeatId?.(nextId);
    sweetboxRef.current?.setHoveredSeatId?.(nextId);
    labelAtlasRef.current?.setHoveredSeatId?.(nextId);
    onHoverSeat?.(nextSeat || null);

    if (nextSeat) {
      const blocked = nextSeat.status === 'sold' || nextSeat.status === 'holding';
      document.body.style.cursor = blocked ? 'not-allowed' : 'pointer';
    } else {
      document.body.style.cursor = 'auto';
    }
    invalidate();
  };

  const scheduleHoverImperative = useCallback(
    (nextSeat) => {
      pendingHoverRef.current = nextSeat || null;
      if (hoverRafRef.current) return;
      hoverRafRef.current = window.requestAnimationFrame(() => {
        hoverRafRef.current = 0;
        flushHoverImperative(pendingHoverRef.current);
      });
    },
    []
  );

  useEffect(() => {
    return () => {
      if (hoverRafRef.current) {
        window.cancelAnimationFrame(hoverRafRef.current);
        hoverRafRef.current = 0;
      }
      document.body.style.cursor = 'auto';
    };
  }, []);

  useEffect(() => {
    if (isPov || !showLabels) {
      if (hoverRafRef.current) {
        window.cancelAnimationFrame(hoverRafRef.current);
        hoverRafRef.current = 0;
      }
      flushHoverImperative(null);
    }
  }, [isPov, showLabels]);

  const handleLabelSelect = useCallback(
    (target) => {
      if (isPov || !target || target.status === 'sold' || target.status === 'holding') return;
      if (hoverRafRef.current) {
        window.cancelAnimationFrame(hoverRafRef.current);
        hoverRafRef.current = 0;
      }
      flushHoverImperative(null);
      onSelectSeat(target);
    },
    [isPov, onSelectSeat]
  );

  // Đo Box3, chuẩn hóa & gộp các mesh dùng chung material gốc của seat.glb (không gắn bumpMap)
  const { seatParts, disposableGeos } = useMemo(() => {
    scene.updateMatrixWorld(true);
    const rawBox = new THREE.Box3().setFromObject(scene);
    const rawSize = new THREE.Vector3();
    const rawCenter = new THREE.Vector3();
    rawBox.getSize(rawSize);
    rawBox.getCenter(rawCenter);

    const normScale = Math.min(
      TARGET_MAX_WIDTH / Math.max(rawSize.x, 0.0001),
      TARGET_MAX_HEIGHT / Math.max(rawSize.y, 0.0001),
      TARGET_MAX_DEPTH / Math.max(rawSize.z, 0.0001)
    );

    const tCenter = new THREE.Matrix4().makeTranslation(
      -rawCenter.x,
      -rawBox.min.y,
      -rawCenter.z
    );
    const sNorm = new THREE.Matrix4().makeScale(normScale, normScale, normScale);
    const rFace = new THREE.Matrix4().makeRotationY(Math.PI);

    const normMatrix = new THREE.Matrix4()
      .multiplyMatrices(rFace, sNorm)
      .multiply(tCenter);

    const groupedByMat = new Map();
    scene.traverse((child) => {
      if (child.isMesh && child.geometry) {
        if (child.material) {
          child.material.flatShading = false;
        }
        const geo = child.geometry;
        if (!geo.attributes.normal) {
          geo.computeVertexNormals();
        }
        const matKey = child.material?.uuid || 'default';
        if (!groupedByMat.has(matKey)) {
          groupedByMat.set(matKey, { material: child.material, items: [] });
        }
        groupedByMat.get(matKey).items.push({
          geometry: geo,
          localMatrix: new THREE.Matrix4().multiplyMatrices(normMatrix, child.matrixWorld),
        });
      }
    });

    const parts = [];
    const toDispose = [];
    const identityMatrix = new THREE.Matrix4();

    groupedByMat.forEach(({ material, items }) => {
      if (items.length === 1) {
        parts.push({
          geometry: items[0].geometry,
          material,
          localMatrix: items[0].localMatrix,
        });
        return;
      }

      const baked = items.map((item) => {
        const g = item.geometry.clone();
        g.applyMatrix4(item.localMatrix);
        return g;
      });
      const merged = mergeGeometries(baked, false);
      if (merged) {
        baked.forEach((g) => g.dispose());
        toDispose.push(merged);
        parts.push({
          geometry: merged,
          material,
          localMatrix: identityMatrix,
        });
      } else {
        baked.forEach((g) => g.dispose());
        items.forEach((item) => {
          parts.push({
            geometry: item.geometry,
            material,
            localMatrix: item.localMatrix,
          });
        });
      }
    });

    return {
      seatParts: parts,
      disposableGeos: toDispose,
    };
  }, [scene]);

  useEffect(() => {
    return () => {
      disposableGeos.forEach((g) => g.dispose());
    };
  }, [disposableGeos]);

  const { chairInstances, singleSeats, sweetboxSeats } = useMemo(() => {
    const chairs = [];
    const singles = [];
    const sweetboxes = [];

    rows.forEach((row) => {
      row.seats.forEach((seat) => {
        if (seat.type === 'sweetbox') {
          sweetboxes.push(seat);
        } else {
          singles.push(seat);
          chairs.push({ x: seat.x, y: seat.y, z: seat.z, seat });
        }
      });
    });

    return {
      chairInstances: chairs,
      singleSeats: singles,
      sweetboxSeats: sweetboxes,
    };
  }, [rows]);

  const effectiveSelected = isPov ? EMPTY_ARRAY : selectedSeatIds;
  const effectiveZone = isPov ? null : activeZoneRows;
  const effectiveZoneSeats = isPov ? null : activeZoneSeatIds;

  return (
    <group>
      {singleSeats.length > 0 &&
        seatParts.map((part, idx) => (
          <GlbPartInstances
            key={`${idx}-${chairInstances.length}`}
            ref={(el) => {
              partRefs.current[idx] = el;
            }}
            part={part}
            chairInstances={chairInstances}
            selectedSeatIds={effectiveSelected}
            activeZoneRows={effectiveZone}
            activeZoneSeatIds={effectiveZoneSeats}
          />
        ))}

      {singleSeats.length > 0 && (
        <SingleArmrestSkirtInstances
          key={`skirts-${chairInstances.length}`}
          ref={skirtRef}
          chairInstances={chairInstances}
          selectedSeatIds={effectiveSelected}
          activeZoneRows={effectiveZone}
          activeZoneSeatIds={effectiveZoneSeats}
          feltWeaveTex={feltWeaveTex}
        />
      )}

      {singleSeats.length > 0 && (
        <SingleCupholderInstances
          key={`cups-${chairInstances.length}`}
          chairInstances={chairInstances}
        />
      )}

      {sweetboxSeats.length > 0 && (
        <SweetboxBooths
          ref={sweetboxRef}
          seats={sweetboxSeats}
          selectedSeatIds={effectiveSelected}
          activeZoneRows={effectiveZone}
          activeZoneSeatIds={effectiveZoneSeats}
          feltWeaveTex={feltWeaveTex}
        />
      )}

      <SeatNumberSprites
        ref={labelAtlasRef}
        rows={rows}
        selectedSeatIds={selectedSeatIds}
        activeZoneRows={activeZoneRows}
        activeZoneSeatIds={activeZoneSeatIds}
        isDenseHall={isDenseHall}
        visible={!isPov && showLabels}
        onHoverSeatIndex={scheduleHoverImperative}
        onSelectSeat={handleLabelSelect}
      />
    </group>
  );
}

const SeatGrid = memo(function SeatGrid({
  rows = AUDITORIUM_ROWS,
  selectedSeatIds = EMPTY_ARRAY,
  onSelectSeat,
  showLabels = true,
  onHoverSeat,
  isPov = false,
  activeZoneRows = null,
  activeZoneSeatIds = null,
  isDenseHall = false,
}) {
  return (
    <group>
      <Suspense fallback={<SeatLoadingFallback rows={rows} />}>
        <GlbSeatInstances
          rows={rows}
          selectedSeatIds={selectedSeatIds}
          onSelectSeat={onSelectSeat}
          showLabels={showLabels}
          onHoverSeat={onHoverSeat}
          isPov={isPov}
          activeZoneRows={activeZoneRows}
          activeZoneSeatIds={activeZoneSeatIds}
          isDenseHall={isDenseHall}
        />
      </Suspense>
    </group>
  );
});

export default SeatGrid;
