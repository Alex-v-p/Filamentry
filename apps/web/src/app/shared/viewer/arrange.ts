/** Where every piece stands in each layout. Pure arithmetic in millimetres, Z up; no three.js. */

import type { Vector } from './view-math';
import type { ViewLayout } from './viewer-types';

export interface Box {
  min: Vector;
  max: Vector;
}

/** One shape on one place: two copies of an object are two pieces with the same key. */
export interface Piece {
  id: string;
  objectKey: string | null;
  plate: string | null;
  /** Where the file puts it. */
  box: Box;
  /** Where it sits in the finished model; `null` when the file doesn't say. */
  assembledBox: Box | null;
}

export interface PlacedPiece {
  id: string;
  /** Start from where it sits in the finished model instead of from where the file puts it. */
  fromAssembled: boolean;
  offset: Vector;
  /** Where it ends up. */
  box: Box;
}

export interface Arrangement {
  /** In the order of the layout. A piece that isn't here doesn't take part. */
  pieces: readonly PlacedPiece[];

  /** What the dimension lines measure; empty when they measure one piece at a time. */
  measured: readonly Box[];

  /** There were too many pieces, so each part stands here once. */
  isOneOfEach: boolean;
}

const ONE_OF_EACH_FROM = 100;

/** Between plates and between pieces, as a share of the largest one. */
const GAP_SHARE = 0.15;

/** "Taken apart" moves a part by this share of the model's size (D10.md, "Viewer"). */
const APART_SHARE = 0.6;

/** A part this close to the middle, as a share of the model's size, stays where it is. */
const MIDDLE_SHARE = 0.01;

/** Rows a little wider than deep fill a view best. */
const ROW_SHAPE = 1.4;

export function arrange(pieces: readonly Piece[], layout: ViewLayout): Arrangement {
  const canAssemble = pieces.length > 0 && pieces.every((piece) => piece.assembledBox !== null);

  switch (layout.kind) {
    case 'as_saved':
      return inGroups([pieces]);
    case 'plates':
      return inGroups(byPlate(pieces, layout.order));
    case 'one_plate':
      return inGroups([pieces.filter((piece) => piece.plate === layout.plate)]);
    case 'all_parts':
      return laidOut(pieces);
    case 'assembled':
      return canAssemble ? assembled(pieces) : laidOut(pieces);
    case 'taken_apart':
      return canAssemble ? takenApart(pieces) : laidOut(pieces);
  }
}

/** Moves the lowest left front corner of everything to the origin, to lay two models on it. */
export function cornerOffset(boxes: readonly Box[]): Vector {
  const { min } = union(boxes);

  return [-min[0], -min[1], -min[2]];
}

/** The box around all of them. Needs at least one. */
export function union(boxes: readonly Box[]): Box {
  const pick = (choose: (...values: number[]) => number, side: 'min' | 'max', axis: number) =>
    boxes.reduce((found, box) => choose(found, box[side][axis]), boxes[0][side][axis]);

  return {
    min: [pick(Math.min, 'min', 0), pick(Math.min, 'min', 1), pick(Math.min, 'min', 2)],
    max: [pick(Math.max, 'max', 0), pick(Math.max, 'max', 1), pick(Math.max, 'max', 2)],
  };
}

export function moved(box: Box, offset: Vector): Box {
  return { min: add(box.min, offset), max: add(box.max, offset) };
}

export function sizeOf({ min, max }: Box): Vector {
  return [max[0] - min[0], max[1] - min[1], max[2] - min[2]];
}

function add(a: Vector, b: Vector): Vector {
  return [a[0] + b[0], a[1] + b[1], a[2] + b[2]];
}

function middleOf({ min, max }: Box): Vector {
  return [(min[0] + max[0]) / 2, (min[1] + max[1]) / 2, (min[2] + max[2]) / 2];
}

function place(piece: Piece, offset: Vector, fromAssembled = false): PlacedPiece {
  const start = fromAssembled ? piece.assembledBox! : piece.box;

  return { id: piece.id, fromAssembled, offset, box: moved(start, offset) };
}

/** Plates in the order of the page. Pieces of a plate that isn't in it come last, not lost. */
function byPlate(pieces: readonly Piece[], order: readonly string[]): (readonly Piece[])[] {
  const known = new Set(order);
  const groups = order.map((plate) => pieces.filter((piece) => piece.plate === plate));
  const rest = pieces.filter((piece) => piece.plate === null || !known.has(piece.plate));

  return [...groups, rest].filter((group) => group.length > 0);
}

/** Groups stand in a row on the floor; inside a group nothing moves. */
function inGroups(groups: readonly (readonly Piece[])[]): Arrangement {
  const filled = groups.filter((group) => group.length > 0);
  const boxes = filled.map((group) => union(group.map((piece) => piece.box)));
  const widths = boxes.map((box) => sizeOf(box)[0]);
  const gap = Math.max(0, ...widths) * GAP_SHARE;
  const totalWidth = widths.reduce((sum, width) => sum + width, 0) + gap * (boxes.length - 1);

  let left = -totalWidth / 2;
  const placed: PlacedPiece[] = [];
  const measured: Box[] = [];

  filled.forEach((group, index) => {
    const box = boxes[index];
    const offset: Vector = [left - box.min[0], -middleOf(box)[1], -box.min[2]];

    placed.push(...group.map((piece) => place(piece, offset)));
    measured.push(moved(box, offset));
    left += widths[index] + gap;
  });

  return { pieces: placed, measured, isOneOfEach: false };
}

/** Rows of pieces on the floor: the largest first, copies beside each other. */
function laidOut(pieces: readonly Piece[]): Arrangement {
  const isOneOfEach = pieces.length >= ONE_OF_EACH_FROM;
  const parts = groupCopies(pieces).sort((a, b) => volumeOf(b[0]) - volumeOf(a[0]));
  const shown = parts.flatMap((copies) => (isOneOfEach ? copies.slice(0, 1) : copies));

  if (!shown.length) {
    return { pieces: [], measured: [], isOneOfEach };
  }

  const footprints = shown.map(({ box }) => sizeOf(box));
  const gap = Math.max(...footprints.map(([x, y]) => Math.max(x, y))) * GAP_SHARE;
  const area = footprints.reduce((sum, [x, y]) => sum + (x + gap) * (y + gap), 0);
  const rowWidth = Math.sqrt(area) * ROW_SHAPE;

  let x = 0;
  let front = 0;
  let rowDepth = 0;

  const placed = shown.map((piece, index) => {
    const [width, depth] = footprints[index];

    if (x > 0 && x + width > rowWidth) {
      x = 0;
      front -= rowDepth + gap;
      rowDepth = 0;
    }

    // Rows grow towards the front, so that the largest pieces stand behind and hide nothing.
    const offset: Vector = [
      x - piece.box.min[0],
      front - depth - piece.box.min[1],
      -piece.box.min[2],
    ];

    x += width + gap;
    rowDepth = Math.max(rowDepth, depth);

    return place(piece, offset);
  });

  return { pieces: centred(placed), measured: [], isOneOfEach };
}

function groupCopies(pieces: readonly Piece[]): Piece[][] {
  const groups = new Map<string, Piece[]>();

  for (const piece of pieces) {
    const key = piece.objectKey === null ? `piece ${piece.id}` : `object ${piece.objectKey}`;

    groups.set(key, [...(groups.get(key) ?? []), piece]);
  }

  return [...groups.values()];
}

function volumeOf({ box }: Piece): number {
  const [x, y, z] = sizeOf(box);

  return x * y * z;
}

function assembled(pieces: readonly Piece[]): Arrangement {
  const placed = centred(pieces.map((piece) => place(piece, [0, 0, 0], true)));

  return {
    pieces: placed,
    measured: [union(placed.map(({ box }) => box))],
    isOneOfEach: false,
  };
}

/** Every part leaves the middle along the axis on which it lies furthest from it. */
function takenApart(pieces: readonly Piece[]): Arrangement {
  const whole = union(pieces.map((piece) => piece.assembledBox!));
  const size = sizeOf(whole);
  const middle = middleOf(whole);

  const placed = pieces.map((piece) => {
    const from = middleOf(piece.assembledBox!);
    const shares = [0, 1, 2].map((axis) =>
      size[axis] > 0 ? (from[axis] - middle[axis]) / size[axis] : 0,
    );
    const axis = shares.reduce(
      (best, share, index) => (Math.abs(share) > Math.abs(shares[best]) ? index : best),
      0,
    );
    const offset = [0, 0, 0];

    if (Math.abs(shares[axis]) > MIDDLE_SHARE) {
      offset[axis] = Math.sign(shares[axis]) * size[axis] * APART_SHARE;
    }

    return place(piece, [offset[0], offset[1], offset[2]], true);
  });

  return { pieces: centred(placed), measured: [], isOneOfEach: false };
}

/** Puts everything together in the middle and on the floor. */
function centred(pieces: readonly PlacedPiece[]): PlacedPiece[] {
  if (!pieces.length) {
    return [];
  }

  const whole = union(pieces.map(({ box }) => box));
  const [x, y] = middleOf(whole);
  const shift: Vector = [-x, -y, -whole.min[2]];

  return pieces.map((piece) => ({
    ...piece,
    offset: add(piece.offset, shift),
    box: moved(piece.box, shift),
  }));
}
