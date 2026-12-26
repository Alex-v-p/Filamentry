/** Small made-up preview meshes, as `imports` writes them. For tests and the pattern page only. */

export interface SyntheticShape {
  /** x, y, z of every corner. */
  corners: readonly number[];
  /** Three corners per triangle. */
  triangles: readonly number[];
}

export interface SyntheticPart {
  name?: string;
  shape: SyntheticShape;
  /** Where the shape stands, for copies of one object. */
  at?: readonly [x: number, y: number, z: number];
  objectKey?: string;
  plate?: string | number;
  copy?: number;
  /** Which shape of the copy it is, for an object of several shapes. */
  shapeNumber?: number;
  /** Where it sits in the finished model. */
  assembledAt?: readonly [x: number, y: number, z: number];
  /** Pairs of corners that border a hole. */
  openEdges?: readonly number[];
}

export interface SyntheticMeshOptions {
  unit?: 'mm' | null;
  simplified?: boolean;
}

export function box(width: number, depth: number, height: number): SyntheticShape {
  const corners = [0, height].flatMap((z) => [
    ...[0, 0, z],
    ...[width, 0, z],
    ...[width, depth, z],
    ...[0, depth, z],
  ]);

  return {
    corners,
    triangles: [
      ...[0, 2, 1, 0, 3, 2],
      ...[4, 5, 6, 4, 6, 7],
      ...[0, 1, 5, 0, 5, 4],
      ...[1, 2, 6, 1, 6, 5],
      ...[2, 3, 7, 2, 7, 6],
      ...[3, 0, 4, 3, 4, 7],
    ],
  };
}

export function pyramid(side: number, height: number): SyntheticShape {
  return {
    corners: [0, 0, 0, side, 0, 0, side, side, 0, 0, side, 0, side / 2, side / 2, height],
    triangles: [0, 2, 1, 0, 3, 2, 0, 1, 4, 1, 2, 4, 2, 3, 4, 3, 0, 4],
  };
}

/** A part of a ring, such as half a sleeve; angles in degrees. */
export function ringPart(
  inner: number,
  outer: number,
  from: number,
  to: number,
  bottom: number,
  top: number,
  steps = 32,
): SyntheticShape {
  const corners: number[] = [];
  const triangles: number[] = [];

  for (let step = 0; step <= steps; step++) {
    const angle = ((from + ((to - from) * step) / steps) * Math.PI) / 180;

    for (const [radius, z] of [
      [inner, bottom],
      [outer, bottom],
      [outer, top],
      [inner, top],
    ]) {
      corners.push(radius * Math.cos(angle), radius * Math.sin(angle), z);
    }
  }

  const quad = (a: number, b: number, c: number, d: number) =>
    triangles.push(a, b, c, ...[a, c, d]);

  for (let step = 0; step < steps; step++) {
    const here = step * 4;
    const next = here + 4;

    for (let side = 0; side < 4; side++) {
      const other = (side + 1) % 4;

      quad(here + side, next + side, next + other, here + other);
    }
  }

  const last = steps * 4;

  quad(0, 1, 2, 3);
  quad(last + 3, last + 2, last + 1, last);

  return { corners, triangles };
}

export function joined(...shapes: readonly SyntheticShape[]): SyntheticShape {
  const corners: number[] = [];
  const triangles: number[] = [];

  for (const shape of shapes) {
    const first = corners.length / 3;

    corners.push(...shape.corners);
    triangles.push(...shape.triangles.map((corner) => corner + first));
  }

  return { corners, triangles };
}

const FLOAT = 5126;
const UNSIGNED_INT = 5125;
const LINES = 1;

/** Copies with the same shape object share one mesh, as in a real preview. */
export function syntheticMesh(
  parts: readonly SyntheticPart[],
  { unit = 'mm', simplified = false }: SyntheticMeshOptions = {},
): ArrayBuffer {
  const chunks: (Float32Array | Uint32Array)[] = [];
  const accessors: object[] = [];
  const bufferViews: object[] = [];
  const meshes: object[] = [];
  const meshOf = new Map<SyntheticShape, number>();
  const nodes: object[] = [];
  let byteLength = 0;

  const store = (data: Float32Array | Uint32Array, details: object) => {
    bufferViews.push({ buffer: 0, byteOffset: byteLength, byteLength: data.byteLength });
    accessors.push({ bufferView: bufferViews.length - 1, ...details });
    chunks.push(data);
    byteLength += data.byteLength;

    return accessors.length - 1;
  };

  const storeCorners = ({ corners }: SyntheticShape) => {
    const side = (axis: number, choose: (a: number, b: number) => number) =>
      corners.filter((_, index) => index % 3 === axis).reduce((a, b) => choose(a, b));
    const data = Float32Array.from(corners);

    return store(data, {
      componentType: FLOAT,
      count: corners.length / 3,
      type: 'VEC3',
      min: [0, 1, 2].map((axis) => Math.fround(side(axis, Math.min))),
      max: [0, 1, 2].map((axis) => Math.fround(side(axis, Math.max))),
    });
  };

  const storeIndices = (indices: readonly number[]) =>
    store(Uint32Array.from(indices), {
      componentType: UNSIGNED_INT,
      count: indices.length,
      type: 'SCALAR',
    });

  for (const part of parts) {
    if (!meshOf.has(part.shape)) {
      const position = storeCorners(part.shape);
      const indices = storeIndices(part.shape.triangles);

      meshes.push({ primitives: [{ attributes: { POSITION: position }, indices }] });
      meshOf.set(part.shape, meshes.length - 1);
    }

    const extras = {
      ...(part.objectKey !== undefined && { object_key: part.objectKey }),
      ...(part.plate !== undefined && { plate: part.plate }),
      ...(part.copy !== undefined && { copy: part.copy }),
      ...(part.shapeNumber !== undefined && { shape: part.shapeNumber }),
      ...(part.assembledAt && {
        assembled: [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, ...part.assembledAt, 1],
      }),
    };
    const place = part.at ? { translation: part.at } : {};

    nodes.push({ name: part.name, mesh: meshOf.get(part.shape), extras, ...place });

    if (part.openEdges) {
      const position = storeCorners(part.shape);
      const indices = storeIndices(part.openEdges);

      meshes.push({ primitives: [{ attributes: { POSITION: position }, indices, mode: LINES }] });
      nodes.push({ mesh: meshes.length - 1, extras, ...place });
    }
  }

  return glb(
    {
      asset: { version: '2.0', extras: { unit, up: 'z', simplified } },
      scene: 0,
      scenes: [{ nodes: nodes.map((_, index) => index) }],
      nodes,
      meshes,
      accessors,
      bufferViews,
      buffers: [{ byteLength }],
    },
    chunks,
    byteLength,
  );
}

/** Header, then the description, then the numbers; every part a multiple of 4 bytes long. */
function glb(
  description: object,
  chunks: readonly (Float32Array | Uint32Array)[],
  byteLength: number,
): ArrayBuffer {
  const json = new TextEncoder().encode(JSON.stringify(description));
  const jsonLength = Math.ceil(json.length / 4) * 4;
  const bytes = new Uint8Array(12 + 8 + jsonLength + 8 + byteLength);
  const view = new DataView(bytes.buffer);

  [0x46546c67, 2, bytes.length, jsonLength, 0x4e4f534a].forEach((word, index) =>
    view.setUint32(index * 4, word, true),
  );
  bytes.fill(0x20, 20, 20 + jsonLength);
  bytes.set(json, 20);
  view.setUint32(20 + jsonLength, byteLength, true);
  view.setUint32(24 + jsonLength, 0x004e4942, true);

  let offset = 28 + jsonLength;

  for (const chunk of chunks) {
    bytes.set(new Uint8Array(chunk.buffer, chunk.byteOffset, chunk.byteLength), offset);
    offset += chunk.byteLength;
  }

  return bytes.buffer;
}
