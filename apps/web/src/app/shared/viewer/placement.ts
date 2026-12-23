/** Puts the pieces of a model where a layout wants them. */

import { Matrix4, Vector3 } from 'three';

import { Arrangement, Box, Piece, arrange } from './arrange';
import type { SceneModel } from './scene-model';
import type { Vector } from './view-math';
import type { Presentation } from './viewer-types';

type Wish = Pick<Presentation, 'factor' | 'layout' | 'shown'>;

export function arrangeModel(model: SceneModel, { factor, layout, shown }: Wish): Arrangement {
  // Without a known unit the file's own numbers are as good as any: nothing is measured then.
  const scale = factor ?? 1;

  const pieces: Piece[] = model.components
    .filter(({ objectKey }) => !shown || (objectKey !== null && shown.includes(objectKey)))
    .map(({ id, objectKey, plate, ownBox, assembledBox }) => ({
      id,
      objectKey,
      plate,
      box: scaled(ownBox, scale),
      assembledBox: assembledBox && scaled(assembledBox, scale),
    }));

  return arrange(pieces, layout);
}

/** The step that moves every piece from where it is now, for a `Motion`. */
export function movingInto(
  model: SceneModel,
  arrangement: Arrangement,
  factor: number | null,
  shift: Vector = [0, 0, 0],
): (progress: number) => void {
  const placed = new Map(arrangement.pieces.map((piece) => [piece.id, piece]));

  const targets = model.components.flatMap((component) => {
    const piece = placed.get(component.id);

    if (!piece) {
      return [];
    }

    const base = piece.fromAssembled ? component.assembledMatrix! : component.ownMatrix;
    const [x, y, z] = piece.offset;
    const offset = new Vector3(x + shift[0], y + shift[1], z + shift[2]);
    const followers = model.holeEdges.filter(({ componentId }) => componentId === component.id);

    return [
      { object: component.object, matrix: matrixFor(base, factor, offset) },
      ...followers.map(({ object }) => ({ object, matrix: matrixFor(base, factor, offset) })),
    ];
  });
  const moves = targets.map(({ object, matrix }) => ({
    object,
    matrix,
    from: new Vector3().setFromMatrixPosition(object.matrix),
    to: new Vector3().setFromMatrixPosition(matrix),
  }));

  return (progress) => {
    for (const { object, matrix, from, to } of moves) {
      object.matrix.copy(matrix).setPosition(new Vector3().lerpVectors(from, to, progress));
      object.matrixWorldNeedsUpdate = true;
    }
  };
}

function matrixFor(base: Matrix4, factor: number | null, offset: Vector3): Matrix4 {
  const scale = factor ?? 1;

  return new Matrix4()
    .makeTranslation(offset)
    .multiply(new Matrix4().makeScale(scale, scale, scale))
    .multiply(base);
}

function scaled({ min, max }: Box, factor: number): Box {
  const by = ([x, y, z]: Vector): Vector => [x * factor, y * factor, z * factor];

  return { min: by(min), max: by(max) };
}
