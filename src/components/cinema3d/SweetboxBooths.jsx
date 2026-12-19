import React, {
  forwardRef,
  memo,
  useEffect,
  useImperativeHandle,
  useLayoutEffect,
  useMemo,
  useRef,
} from 'react';
import * as THREE from 'three';
import { useThree } from '@react-three/fiber';
import { mergeGeometries } from 'three/examples/jsm/utils/BufferGeometryUtils.js';
import { createHollowCupholderGeometry, createRoundedRectExtrude } from './cinemaAssets';

const BOOTH_COLORS = {
  normal: new THREE.Color('#a6141d'),
  hover: new THREE.Color('#e8b94a'),
  selected: new THREE.Color('#f59e0b'),
  sold: new THREE.Color('#2b2d34'),
  holding: new THREE.Color('#9a5824'),
  dimmed: new THREE.Color('#4a1c22'),
};

function placeGeo(geo, x, y, z, rx = 0, ry = 0, rz = 0) {
  if (rx !== 0) geo.rotateX(rx);
  if (ry !== 0) geo.rotateY(ry);
  if (rz !== 0) geo.rotateZ(rz);
  geo.translate(x, y, z);
  return geo;
}

function mergeNormalizedParts(parts) {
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
  return merged;
}

function createSweetboxWingGeometry() {
  const shape = new THREE.Shape();
  shape.moveTo(0.34, 0.018);
  shape.lineTo(0.34, 1.13);
  shape.quadraticCurveTo(0.34, 1.2, 0.25, 1.2);
  shape.lineTo(-0.16, 1.25);
  shape.quadraticCurveTo(-0.4, 1.25, -0.4, 1.01);
  shape.lineTo(-0.4, 0.1);
  shape.quadraticCurveTo(-0.4, 0.018, -0.31, 0.018);
  shape.closePath();

  const wingGeo = new THREE.ExtrudeGeometry(shape, {
    depth: 0.056,
    bevelEnabled: true,
    bevelThickness: 0.018,
    bevelSize: 0.018,
    bevelSegments: 5,
    curveSegments: 28,
  });
  wingGeo.translate(0, 0, -0.028);
  wingGeo.rotateY(-Math.PI / 2);
  wingGeo.computeVertexNormals();
  return wingGeo;
}

function createSweetboxArmrestWithHoleGeometry() {
  const hw = 0.057;
  const yMin = -0.29;
  const yMax = 0.17;
  const r = 0.036;

  const shape = new THREE.Shape();
  shape.moveTo(-hw + r, yMin);
  shape.lineTo(hw - r, yMin);
  shape.quadraticCurveTo(hw, yMin, hw, yMin + r);
  shape.lineTo(hw, yMax - r);
  shape.quadraticCurveTo(hw, yMax, hw - r, yMax);
  shape.lineTo(-hw + r, yMax);
  shape.quadraticCurveTo(-hw, yMax, -hw, yMax - r);
  shape.lineTo(-hw, yMin + r);
  shape.quadraticCurveTo(-hw, yMin, -hw + r, yMin);

  const hole = new THREE.Path();
  hole.absarc(0, -0.222, 0.042, 0, Math.PI * 2, true);
  shape.holes.push(hole);

  const geo = new THREE.ExtrudeGeometry(shape, {
    depth: 0.064,
    bevelEnabled: true,
    bevelThickness: 0.008,
    bevelSize: 0.006,
    bevelSegments: 4,
    curveSegments: 24,
  });
  geo.rotateX(Math.PI / 2);
  geo.translate(0, 0.537, 0);
  geo.computeVertexNormals();
  return geo;
}

function createArchedBackrestGeometry() {
  const w = 1.22;
  const hw = w / 2;
  const shape = new THREE.Shape();

  shape.moveTo(-hw + 0.05, -0.36);
  shape.lineTo(hw - 0.05, -0.36);
  shape.quadraticCurveTo(hw, -0.36, hw, -0.3);
  shape.lineTo(hw, 0.3);
  shape.quadraticCurveTo(0, 0.44, -hw, 0.3);
  shape.lineTo(-hw, -0.3);
  shape.quadraticCurveTo(-hw, -0.36, -hw + 0.05, -0.36);

  const geo = new THREE.ExtrudeGeometry(shape, {
    depth: 0.1,
    bevelEnabled: true,
    bevelThickness: 0.024,
    bevelSize: 0.024,
    bevelSegments: 5,
    curveSegments: 28,
  });
  geo.center();
  geo.computeVertexNormals();
  return geo;
}

function buildSweetboxGeometries() {
  const wingGeo = createSweetboxWingGeometry();
  const cushion = createRoundedRectExtrude(1.22, 0.18, 0.54, 0.07, 0.028, {
    bevelSegments: 4,
    curveSegments: 20,
  });
  const backrest = createArchedBackrestGeometry();
  const armrest = createSweetboxArmrestWithHoleGeometry();

  const velvetParts = [
    placeGeo(cushion.clone(), 0, 0.33, -0.07),
    placeGeo(backrest.clone(), 0, 0.77, 0.22, 0.14),
    placeGeo(wingGeo.clone(), -0.662, 0, 0),
    placeGeo(wingGeo.clone(), 0.662, 0, 0),
    placeGeo(armrest.clone(), -0.56, 0, 0),
    placeGeo(armrest.clone(), 0.56, 0, 0),
  ];

  const centerSeam = new THREE.BoxGeometry(0.014, 0.012, 0.46);
  const cupHolder = createHollowCupholderGeometry({
    radialSegments: 24,
    outerRadius: 0.0355,
    outerBottomRadius: 0.029,
    rimRadius: 0.0445,
    innerTopRadius: 0.0325,
    innerBottomRadius: 0.0265,
    depth: 0.082,
    rimHeight: 0.007,
  });

  const hardwareParts = [
    placeGeo(new THREE.BoxGeometry(1.24, 0.24, 0.56), 0, 0.12, 0.01),
    placeGeo(centerSeam, 0, 0.422, -0.07),
    placeGeo(cupHolder.clone(), -0.56, 0.546, -0.222),
    placeGeo(cupHolder.clone(), 0.56, 0.546, -0.222),
  ];

  wingGeo.dispose();
  cushion.dispose();
  backrest.dispose();
  armrest.dispose();
  cupHolder.dispose();

  return {
    velvetGeo: mergeNormalizedParts(velvetParts),
    hardwareGeo: mergeNormalizedParts(hardwareParts),
  };
}

const SweetboxBooths = memo(
  forwardRef(function SweetboxBooths(
    {
      seats,
      selectedSeatIds = [],
      activeZoneRows = null,
      activeZoneSeatIds = null,
      feltWeaveTex = null,
    },
    ref
  ) {
    const { invalidate } = useThree();
    const velvetRef = useRef(null);
    const hardwareRef = useRef(null);
    const hoveredIdRef = useRef(null);

    const geometries = useMemo(() => buildSweetboxGeometries(), []);

    useEffect(() => {
      return () => {
        geometries.velvetGeo.dispose();
        geometries.hardwareGeo.dispose();
      };
    }, [geometries]);

    const materials = useMemo(() => {
      const velvetMat = new THREE.MeshStandardMaterial({
        color: '#ffffff',
        roughness: 0.92,
        metalness: 0.02,
        bumpMap: feltWeaveTex,
        bumpScale: 0.012,
        roughnessMap: feltWeaveTex,
        flatShading: false,
      });
      const hardwareMat = new THREE.MeshStandardMaterial({
        color: '#14151c',
        roughness: 0.32,
        metalness: 0.18,
        flatShading: false,
      });

      return {
        velvetMat,
        hardwareMat,
        dispose: () => {
          velvetMat.dispose();
          hardwareMat.dispose();
        },
      };
    }, [feltWeaveTex]);

    useEffect(() => () => materials.dispose(), [materials]);

    const seatIndexMap = useMemo(() => {
      const map = new Map();
      seats.forEach((s, idx) => map.set(s.id, idx));
      return map;
    }, [seats]);

    const selectedSet = useMemo(() => new Set(selectedSeatIds), [selectedSeatIds]);
    const zoneRowSet = useMemo(
      () => (activeZoneRows && activeZoneRows.length > 0 ? new Set(activeZoneRows) : null),
      [activeZoneRows]
    );
    const zoneSeatSet = useMemo(
      () => (activeZoneSeatIds && activeZoneSeatIds.length > 0 ? new Set(activeZoneSeatIds) : null),
      [activeZoneSeatIds]
    );

    const resolveBoothColor = (seat, hoverId) => {
      const status = seat.status || 'available';
      if (status === 'sold') return BOOTH_COLORS.sold;
      if (status === 'holding') return BOOTH_COLORS.holding;
      if (zoneSeatSet ? !zoneSeatSet.has(seat.id) : zoneRowSet && !zoneRowSet.has(seat.row)) {
        return BOOTH_COLORS.dimmed;
      }
      if (selectedSet.has(seat.id)) return BOOTH_COLORS.selected;
      if (seat.id === hoverId) return BOOTH_COLORS.hover;
      return BOOTH_COLORS.normal;
    };

    useImperativeHandle(
      ref,
      () => ({
        setHoveredSeatId(nextId) {
          const prevId = hoveredIdRef.current;
          const mesh = velvetRef.current;
          if (prevId === nextId || !mesh) return;
          hoveredIdRef.current = nextId;

          const prevIdx = prevId ? seatIndexMap.get(prevId) : undefined;
          const nextIdx = nextId ? seatIndexMap.get(nextId) : undefined;
          if (prevIdx !== undefined) {
            mesh.setColorAt(prevIdx, resolveBoothColor(seats[prevIdx], nextId));
          }
          if (nextIdx !== undefined) {
            mesh.setColorAt(nextIdx, resolveBoothColor(seats[nextIdx], nextId));
          }
          if ((prevIdx !== undefined || nextIdx !== undefined) && mesh.instanceColor) {
            mesh.instanceColor.needsUpdate = true;
            invalidate();
          }
        },
      }),
      [seatIndexMap, seats, selectedSet, zoneRowSet, zoneSeatSet, invalidate]
    );

    useLayoutEffect(() => {
      if (seats.length === 0) return;
      const mat = new THREE.Matrix4();
      for (let i = 0; i < seats.length; i++) {
        const seat = seats[i];
        mat.makeTranslation(seat.x, seat.y, seat.z);
        velvetRef.current?.setMatrixAt(i, mat);
        hardwareRef.current?.setMatrixAt(i, mat);
      }
      [velvetRef.current, hardwareRef.current].forEach((m) => {
        if (!m) return;
        m.instanceMatrix.needsUpdate = true;
        m.computeBoundingSphere();
      });
      invalidate();
    }, [seats, invalidate]);

    useLayoutEffect(() => {
      const mesh = velvetRef.current;
      if (!mesh || seats.length === 0) return;
      for (let i = 0; i < seats.length; i++) {
        mesh.setColorAt(i, resolveBoothColor(seats[i], hoveredIdRef.current));
      }
      if (mesh.instanceColor) {
        mesh.instanceColor.needsUpdate = true;
      }
      invalidate();
    }, [seats, selectedSet, zoneRowSet, zoneSeatSet, materials, invalidate]);

    if (seats.length === 0) return null;

    return (
      <group>
        <instancedMesh
          ref={velvetRef}
          frustumCulled={false}
          castShadow={false}
          receiveShadow={false}
          raycast={() => null}
          args={[geometries.velvetGeo, materials.velvetMat, seats.length]}
        />
        <instancedMesh
          ref={hardwareRef}
          frustumCulled={false}
          castShadow={false}
          receiveShadow={false}
          raycast={() => null}
          args={[geometries.hardwareGeo, materials.hardwareMat, seats.length]}
        />
      </group>
    );
  })
);

export default SweetboxBooths;
