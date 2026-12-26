/** Turns the bytes of a preview mesh into three.js objects, one per component of the file. */

import {
  Box3,
  BufferGeometry,
  DoubleSide,
  Group,
  LineBasicMaterial,
  LineSegments,
  Material,
  Matrix4,
  Mesh,
  MeshStandardMaterial,
  Object3D,
  Texture,
  Vector3,
} from 'three';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';

import type { Box } from './arrange';
import type { NamedComponent } from './component-state';
import { InvalidMeshError, MeshInfo } from './viewer-types';

export interface SceneComponent extends NamedComponent {
  object: Object3D;
  material: MeshStandardMaterial;

  /** Where the file puts it, in the file's own units. */
  ownMatrix: Matrix4;
  ownBox: Box;

  /** Where it sits in the finished model; `null` when the file doesn't say. */
  assembledMatrix: Matrix4 | null;
  assembledBox: Box | null;
}

/** The open edges of a damaged component. They move with it. */
export interface HoleEdges {
  object: Object3D;
  material: LineBasicMaterial;
  ownMatrix: Matrix4;
  componentId: string;
}

export interface SceneModel {
  group: Group;
  components: SceneComponent[];
  holeEdges: HoleEdges[];
  info: MeshInfo;
}

/** What `imports` writes on a node besides its name (docs/architecture/README.md, "Preview mesh"). */
interface NodeFacts {
  name?: unknown;
  object_key?: unknown;
  plate?: unknown;
  copy?: unknown;
  /** The number of the shape within its copy: an object can have several. */
  shape?: unknown;
  assembled?: unknown;
}

export async function parseModel(data: ArrayBuffer): Promise<SceneModel> {
  try {
    const gltf = await new GLTFLoader().parseAsync(data, '');
    const extras = (gltf.asset as { extras?: { unit?: unknown; simplified?: unknown } }).extras;

    return buildModel(gltf.scene, {
      unit: extras?.unit === 'mm' ? 'mm' : null,
      simplified: extras?.simplified === true,
    });
  } catch (error) {
    if (error instanceof InvalidMeshError || isOutOfMemory(error)) {
      throw error;
    }

    throw new InvalidMeshError('This file cannot be shown in 3D.', { cause: error });
  }
}

/**
 * Says nothing about the file. Browsers report a failed allocation as a `RangeError`, or in words of
 * their own. A download that broke off can give one too, and is no damaged file either.
 */
function isOutOfMemory(error: unknown): boolean {
  return error instanceof RangeError || /out of memory/i.test(String(error));
}

function buildModel(root: Object3D, details: Pick<MeshInfo, 'unit' | 'simplified'>): SceneModel {
  root.updateMatrixWorld(true);

  const nodes = componentNodes(root);
  const group = new Group();
  const components: SceneComponent[] = [];
  const edgeNodes: { object: Object3D; ownMatrix: Matrix4 }[] = [];

  // Every node goes straight into the group, so that its matrix alone says where it stands.
  for (const object of nodes) {
    const ownMatrix = object.matrixWorld.clone();

    group.add(object);
    object.matrixAutoUpdate = false;

    if (holdsMesh(object)) {
      components.push(componentOf(object, ownMatrix, components.length));
    } else {
      edgeNodes.push({ object, ownMatrix });
    }
  }

  const whole = new Box3();

  for (const { ownBox } of components) {
    whole.expandByPoint(new Vector3(...ownBox.min)).expandByPoint(new Vector3(...ownBox.max));
  }

  const size = whole.getSize(new Vector3());
  const holeEdges = edgeNodes.flatMap(({ object, ownMatrix }) => {
    const edges = edgesOf(object, ownMatrix, components);

    if (!edges) {
      group.remove(object);
      disposeTree(object);
    }

    return edges ? [edges] : [];
  });

  if (whole.isEmpty() || ![size.x, size.y, size.z].every(Number.isFinite)) {
    disposeTree(group);
    throw new InvalidMeshError('This file holds no shape that can be shown.');
  }

  return {
    group,
    components,
    holeEdges,
    info: {
      size: { x: size.x, y: size.y, z: size.z },
      ...details,
      componentCount: components.length,
      canAssemble: components.every(({ assembledMatrix }) => assembledMatrix !== null),
      hasHoleEdges: holeEdges.length > 0,
    },
  };
}

function componentNodes(root: Object3D): Object3D[] {
  let nodes = root.children;

  // Some exporters wrap everything in one empty node.
  while (nodes.length === 1 && !isDrawn(nodes[0]) && nodes[0].children.length > 0) {
    nodes = nodes[0].children;
  }

  return nodes.filter((node) => {
    let hasShape = false;

    node.traverse((child) => {
      hasShape ||= isDrawn(child);
    });

    return hasShape;
  });
}

function isDrawn(object: Object3D): boolean {
  return object instanceof Mesh || object instanceof LineSegments;
}

function holdsMesh(object: Object3D): boolean {
  let found = false;

  object.traverse((child) => {
    found ||= child instanceof Mesh;
  });

  return found;
}

function componentOf(object: Object3D, ownMatrix: Matrix4, index: number): SceneComponent {
  // Each component gets its own material, so that one can be highlighted.
  const material = new MeshStandardMaterial({
    flatShading: true,
    roughness: 0.65,
    metalness: 0.05,
    side: DoubleSide,
  });

  object.traverse((child) => {
    if (child instanceof Mesh) {
      disposeMaterials(child.material);
      child.material = material;
    }
  });

  const facts = object.userData as NodeFacts;
  const assembledMatrix = readMatrix(facts.assembled);

  return {
    id: `component-${index}`,
    // The loader rewrites names for its own use and keeps the original in `userData`.
    name: readText(facts.name) ?? readText(object.name),
    objectKey: readText(facts.object_key),
    plate: readText(facts.plate),
    object,
    material,
    ownMatrix,
    ownBox: boxUnder(object, ownMatrix),
    assembledMatrix,
    assembledBox: assembledMatrix && boxUnder(object, assembledMatrix),
  };
}

/** `null` when it isn't clear which component they belong to: then they could stand anywhere. */
function edgesOf(
  object: Object3D,
  ownMatrix: Matrix4,
  components: readonly SceneComponent[],
): HoleEdges | null {
  const facts = object.userData as NodeFacts;
  const key = readText(facts.object_key);
  const named = components.find((component) => {
    const other = component.object.userData as NodeFacts;

    return (
      key !== null &&
      component.objectKey === key &&
      other.copy === facts.copy &&
      other.shape === facts.shape
    );
  });
  const owner = named ?? (components.length === 1 ? components[0] : null);

  if (!owner) {
    return null;
  }

  const material = new LineBasicMaterial({ depthTest: false });

  object.traverse((child) => {
    if (child instanceof LineSegments) {
      disposeMaterials(child.material as Material);
      child.material = material;
    }
  });

  return {
    object,
    material,
    ownMatrix,
    componentId: owner.id,
  };
}

/** Identifiers may be written as numbers. An empty one is no identifier. */
function readText(value: unknown): string | null {
  return typeof value === 'number' || (typeof value === 'string' && value !== '')
    ? String(value)
    : null;
}

/**
 * ASSUMPTION(assembled-matrix): 16 numbers, column by column as glTF writes a matrix, which take the
 * place of the node's own matrix.
 */
function readMatrix(value: unknown): Matrix4 | null {
  const isMatrix =
    Array.isArray(value) && value.length === 16 && value.every((part) => Number.isFinite(part));

  return isMatrix ? new Matrix4().fromArray(value as number[]) : null;
}

function boxUnder(object: Object3D, matrix: Matrix4): Box {
  object.matrix.copy(matrix);
  object.updateMatrixWorld(true);

  // A turned box is larger than the turned shape in it, so then every corner of the shape counts.
  const isTurned = [1, 2, 4, 6, 8, 9].some((index) => Math.abs(matrix.elements[index]) > 1e-9);
  const { min, max } = new Box3().setFromObject(object, isTurned);

  return { min: [min.x, min.y, min.z], max: [max.x, max.y, max.z] };
}

function disposeMaterials(materials: Material | Material[]): void {
  for (const material of [materials].flat()) {
    for (const value of Object.values(material)) {
      if (value instanceof Texture) {
        value.dispose();
      }
    }

    material.dispose();
  }
}

/** Frees the GPU memory of everything below `root`. */
export function disposeTree(root: Object3D): void {
  root.traverse((child) => {
    if (child instanceof Mesh || child instanceof LineSegments) {
      (child.geometry as BufferGeometry).dispose();
      disposeMaterials(child.material as Material | Material[]);
    }
  });
}
