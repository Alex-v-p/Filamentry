/** Turns preview bytes into a three.js object that stands centred on the floor. */

import {
  Box3,
  BufferGeometry,
  DoubleSide,
  Group,
  Material,
  Mesh,
  MeshStandardMaterial,
  Object3D,
  Texture,
  Vector3,
} from 'three';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import { STLLoader } from 'three/addons/loaders/STLLoader.js';

import type { NamedComponent } from './component-state';
import { InvalidMeshError, MeshFormat, MeshInfo } from './viewer-types';

export interface SceneComponent extends NamedComponent {
  object: Object3D;
  material: MeshStandardMaterial;
}

export interface SceneModel {
  group: Group;
  /** The group position that centres this model on the floor. */
  centredAt: Vector3;
  components: SceneComponent[];
  info: MeshInfo;
}

export async function parseModel(data: ArrayBuffer, format: MeshFormat): Promise<SceneModel> {
  try {
    return format === 'glb' ? await parseGlb(data) : parseStl(data);
  } catch (error) {
    if (error instanceof InvalidMeshError) {
      throw error;
    }

    throw new InvalidMeshError('This file cannot be shown in 3D.', { cause: error });
  }
}

async function parseGlb(data: ArrayBuffer): Promise<SceneModel> {
  const gltf = await new GLTFLoader().parseAsync(data, '');
  const extras = (gltf.asset as { extras?: { unit?: unknown; simplified?: unknown } }).extras;
  let nodes: Object3D[] = gltf.scene.children;

  // Some exporters wrap everything in one empty node.
  while (nodes.length === 1 && !(nodes[0] instanceof Mesh) && nodes[0].children.length > 0) {
    nodes = nodes[0].children;
  }

  return buildModel(gltf.scene, nodes, {
    unit: extras?.unit === 'mm' ? 'mm' : null,
    simplified: extras?.simplified === true,
  });
}

function parseStl(data: ArrayBuffer): SceneModel {
  const mesh = new Mesh(new STLLoader().parse(data));
  const root = new Group();

  root.add(mesh);

  // STL carries neither units nor names.
  return buildModel(root, [mesh], { unit: null, simplified: false });
}

function buildModel(
  root: Object3D,
  nodes: readonly Object3D[],
  details: Pick<MeshInfo, 'unit' | 'simplified'>,
): SceneModel {
  root.updateMatrixWorld(true);

  const box = new Box3().setFromObject(root);
  const size = box.getSize(new Vector3());

  if (box.isEmpty() || ![size.x, size.y, size.z].every(Number.isFinite)) {
    disposeTree(root);
    throw new InvalidMeshError('This file holds no shape that can be shown.');
  }

  const centre = box.getCenter(new Vector3());
  const group = new Group();

  group.add(root);
  const centredAt = new Vector3(-centre.x, -centre.y, -box.min.z);

  group.position.copy(centredAt);

  const components = nodes.map((object, index) => {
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

    // The loader rewrites names for its own use and keeps the original in `userData`.
    const name = (object.userData['name'] as string | undefined) ?? object.name;

    return { id: `component-${index}`, name: name || null, object, material };
  });

  return {
    group,
    centredAt,
    components,
    info: {
      size: { x: size.x, y: size.y, z: size.z },
      ...details,
      componentCount: components.length,
    },
  };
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
    if (child instanceof Mesh) {
      (child.geometry as BufferGeometry).dispose();
      disposeMaterials(child.material);
    }
  });
}
