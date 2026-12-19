import { mkdirSync, writeFileSync } from "node:fs";
import { dirname, resolve } from "node:path";

// Deterministic development-only GLB. Dimensions are metres; origin is the
// screen bottom centre; +Y is up and -Z points toward the screen.
const output = resolve("frontend/public/dev-assets/cgv3d-poc-auditorium.glb");
mkdirSync(dirname(output), { recursive: true });

// Derived from standard-auditorium in staticCinemaLayout.ts and
// computeGrayboxAuditoriumBounds(): no seat coordinates are changed here.
const room = {
  width: 19.8,
  screenZ: -14.3,
  rearWallZ: 8.35,
  height: 8.03,
  seatingCenterZ: -0.675,
  seatingCenterY: 2.34,
};
const boxes = [
  { name: "Floor", center: [0, -0.1, (room.screenZ + room.rearWallZ) / 2], size: [room.width, 0.2, room.rearWallZ - room.screenZ], color: [0.08, 0.1, 0.14, 1] },
  { name: "ProjectionScreen", center: [0, 3.8544, room.screenZ - 0.125], size: [15.048, 6.4, 0.25], color: [0.92, 0.95, 1, 1], emissive: [0.18, 0.2, 0.24] },
  { name: "LeftWall", center: [-room.width / 2, room.height / 2, (room.screenZ + room.rearWallZ) / 2], size: [0.25, room.height, room.rearWallZ - room.screenZ], color: [0.12, 0.14, 0.2, 1] },
  { name: "RightWall", center: [room.width / 2, room.height / 2, (room.screenZ + room.rearWallZ) / 2], size: [0.25, room.height, room.rearWallZ - room.screenZ], color: [0.12, 0.14, 0.2, 1] },
  { name: "Ceiling", center: [0, room.height - 0.125, (room.screenZ + room.rearWallZ) / 2], size: [room.width, 0.25, room.rearWallZ - room.screenZ], color: [0.04, 0.05, 0.08, 1] },
  { name: "SeatingPlatform", center: [0, 0.125, room.seatingCenterZ], size: [15.2, 0.25, 14.8], color: [0.18, 0.12, 0.1, 1] },
];

const positions = [];
const normals = [];
const indices = [];
const primitives = [];
const materials = boxes.map((box) => ({
  pbrMetallicRoughness: {
    baseColorFactor: box.color,
    metallicFactor: 0,
    roughnessFactor: 0.82,
  },
  emissiveFactor: box.emissive ?? [0, 0, 0],
}));

function addBox(box, materialIndex) {
  const [cx, cy, cz] = box.center;
  const [sx, sy, sz] = box.size;
  const x = sx / 2;
  const y = sy / 2;
  const z = sz / 2;
  const faces = [
    [[0, 0, 1], [[-x, -y, z], [x, -y, z], [x, y, z], [-x, y, z]]],
    [[0, 0, -1], [[x, -y, -z], [-x, -y, -z], [-x, y, -z], [x, y, -z]]],
    [[1, 0, 0], [[x, -y, z], [x, -y, -z], [x, y, -z], [x, y, z]]],
    [[-1, 0, 0], [[-x, -y, -z], [-x, -y, z], [-x, y, z], [-x, y, -z]]],
    [[0, 1, 0], [[-x, y, z], [x, y, z], [x, y, -z], [-x, y, -z]]],
    [[0, -1, 0], [[-x, -y, -z], [x, -y, -z], [x, -y, z], [-x, -y, z]]],
  ];
  const base = positions.length / 3;
  for (const [normal, corners] of faces) {
    for (const corner of corners) {
      positions.push(corner[0] + cx, corner[1] + cy, corner[2] + cz);
      normals.push(...normal);
    }
  }
  for (let face = 0; face < 6; face += 1) {
    const i = base + face * 4;
    indices.push(i, i + 1, i + 2, i, i + 2, i + 3);
  }
  primitives.push({ materialIndex, base, count: 24 });
}

boxes.forEach(addBox);

const positionBytes = Buffer.from(new Float32Array(positions).buffer);
const normalBytes = Buffer.from(new Float32Array(normals).buffer);
const indexBytes = Buffer.from(new Uint32Array(indices).buffer);
const chunks = [positionBytes, normalBytes, indexBytes];
const bufferViews = [];
let offset = 0;
for (const chunk of chunks) {
  bufferViews.push({ buffer: 0, byteOffset: offset, byteLength: chunk.length });
  offset += chunk.length;
}
const binary = Buffer.concat(chunks);
const accessors = [
  { bufferView: 0, componentType: 5126, count: positions.length / 3, type: "VEC3", min: [-9.9, -0.2, -14.55], max: [9.9, 8.03, 8.35] },
  { bufferView: 1, componentType: 5126, count: normals.length / 3, type: "VEC3" },
  { bufferView: 2, componentType: 5125, count: indices.length, type: "SCALAR" },
];
const meshes = [{
  name: "CGV3D_POC_Auditorium",
  primitives: [{ attributes: { POSITION: 0, NORMAL: 1 }, indices: 2, material: 0 }],
}];
const nodes = [{ name: "CGV3D_POC_Auditorium", mesh: 0 }];
const json = {
  asset: { version: "2.0", generator: "CGV3D deterministic Phase 1B POC" },
  scene: 0,
  scenes: [{ nodes: nodes.map((_, index) => index) }],
  nodes,
  meshes,
  materials,
  accessors,
  bufferViews,
  buffers: [{ byteLength: binary.length }],
  extras: {
    cgv3d: {
      coordinateSystem: { handedness: "RIGHT_HANDED", up: "+Y", forward: "-Z", unit: "meter" },
      origin: "SCREEN_BOTTOM_CENTER",
      anchors: {
        screenBottomCenter: [0, 0.6544, -14.3],
        screenCenter: [0, 3.8544, -14.3],
        screenNormal: [0, 0, 1],
        floorOrigin: [0, 0, 0],
        seatingCenter: [0, room.seatingCenterY, room.seatingCenterZ],
      },
    },
  },
};

function pad4(buffer) {
  return Buffer.concat([buffer, Buffer.alloc((4 - (buffer.length % 4)) % 4)]);
}
const jsonBytes = pad4(Buffer.from(JSON.stringify(json), "utf8"));
const binBytes = pad4(binary);
const totalLength = 12 + 8 + jsonBytes.length + 8 + binBytes.length;
const glb = Buffer.alloc(totalLength);
let cursor = 0;
glb.writeUInt32LE(0x46546c67, cursor); cursor += 4;
glb.writeUInt32LE(2, cursor); cursor += 4;
glb.writeUInt32LE(totalLength, cursor); cursor += 4;
glb.writeUInt32LE(jsonBytes.length, cursor); cursor += 4;
glb.writeUInt32LE(0x4e4f534a, cursor); cursor += 4;
jsonBytes.copy(glb, cursor); cursor += jsonBytes.length;
glb.writeUInt32LE(binBytes.length, cursor); cursor += 4;
glb.writeUInt32LE(0x004e4942, cursor); cursor += 4;
binBytes.copy(glb, cursor);
writeFileSync(output, glb);
console.log(`Wrote ${output} (${glb.length} bytes)`);
