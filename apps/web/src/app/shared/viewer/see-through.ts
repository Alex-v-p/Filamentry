/** Lets some shapes fade while the others stay solid. */

import { FrontSide, Mesh, MeshBasicMaterial, Object3D } from 'three';

import type { SceneComponent } from './scene-model';

/** Marks the copies that only write depth. */
const DEPTH_ONLY = 'depthOnly';

/**
 * A see-through shape shows its own back and inside through its front, which reads as noise. So its
 * depth is drawn first, after the solid model, and then only its nearest surface in colour.
 */
export function setOpacity(components: readonly SceneComponent[], opacity: number): void {
  const isSolid = opacity >= 1;

  for (const { object, material } of components) {
    const wasSolid = !material.transparent;

    material.opacity = opacity;

    // The rest only changes between solid and see-through, not with every step of a slider.
    if (isSolid === wasSolid) {
      continue;
    }

    material.transparent = !isSolid;

    // Where a solid shape has the same surface, that one is in front.
    material.polygonOffset = !isSolid;
    material.polygonOffsetFactor = 1;
    material.polygonOffsetUnits = 1;
    material.needsUpdate = true;

    for (const mesh of meshesIn(object)) {
      mesh.renderOrder = isSolid ? 0 : 2;
    }

    if (isSolid) {
      removeDepthCopies(object);
    } else {
      addDepthCopies(object);
    }
  }
}

/** They share the geometry of the model, so only their own material is freed. */
function removeDepthCopies(object: Object3D): void {
  for (const copy of meshesIn(object).filter((mesh) => mesh.userData[DEPTH_ONLY])) {
    copy.removeFromParent();
    (copy.material as MeshBasicMaterial).dispose();
  }
}

function addDepthCopies(object: Object3D): void {
  for (const mesh of meshesIn(object)) {
    const copy = new Mesh(
      mesh.geometry,
      new MeshBasicMaterial({
        colorWrite: false,
        transparent: true,
        side: FrontSide,
        polygonOffset: true,
        polygonOffsetFactor: 1,
        polygonOffsetUnits: 1,
      }),
    );

    copy.renderOrder = 1;
    copy.userData[DEPTH_ONLY] = true;
    mesh.add(copy);
  }
}

function meshesIn(object: Object3D): Mesh[] {
  const meshes: Mesh[] = [];

  object.traverse((child) => {
    if (child instanceof Mesh) {
      meshes.push(child);
    }
  });

  return meshes;
}
