/** Width, depth and height lines beside a box, as the camera sees them. No three.js. */

import type { Box } from './arrange';
import { sideText } from './size-text';
import type { Vector } from './view-math';

export interface ScreenPoint {
  x: number;
  y: number;
}

export interface DimensionLine {
  id: string;
  /** `"12 mm"` */
  label: string;
  /** The line with a tick at both ends, for an SVG path. */
  path: string;
  middle: ScreenPoint;
}

/** Turns a place in the scene into one on the canvas; `null` behind the camera. */
export type Project = (point: Vector) => ScreenPoint | null;

/** Between the box and its lines, as a share of its longest side. */
const DISTANCE_SHARE = 0.1;

const HALF_TICK_PX = 7;

/** A line that points at the camera says nothing, and its label would cover the model. */
const SHORTEST_PX = 24;

export function dimensionLines(
  boxes: readonly Box[],
  camera: Vector,
  project: Project,
): DimensionLine[] {
  return boxes.flatMap((box, index) =>
    linesAround(box, camera).flatMap(({ side, from, to, length }) => {
      const start = project(from);
      const end = project(to);

      if (!start || !end || Math.hypot(end.x - start.x, end.y - start.y) < SHORTEST_PX) {
        return [];
      }

      return [
        {
          id: `${index}-${side}`,
          label: `${sideText(length)} mm`,
          path: pathWithTicks(start, end),
          middle: { x: (start.x + end.x) / 2, y: (start.y + end.y) / 2 },
        },
      ];
    }),
  );
}

/** How far the lines reach outside the box, so that the camera can leave room for them. */
export function roomForLines(box: Box): number {
  const sides = [0, 1, 2].map((axis) => box.max[axis] - box.min[axis]);

  return Math.max(...sides) * DISTANCE_SHARE;
}

/** Width and depth along the floor on the near sides; height at the right or left of the box. */
function linesAround(box: Box, camera: Vector) {
  const { min, max } = box;
  const distance = roomForLines(box);
  const isRight = camera[0] >= (min[0] + max[0]) / 2;
  const isBack = camera[1] >= (min[1] + max[1]) / 2;
  const nearX = isRight ? max[0] + distance : min[0] - distance;
  const nearY = isBack ? max[1] + distance : min[1] - distance;
  const farY = isBack ? min[1] : max[1];

  return [
    {
      side: 'width',
      from: [min[0], nearY, min[2]] as Vector,
      to: [max[0], nearY, min[2]] as Vector,
      length: max[0] - min[0],
    },
    {
      side: 'depth',
      from: [nearX, min[1], min[2]] as Vector,
      to: [nearX, max[1], min[2]] as Vector,
      length: max[1] - min[1],
    },
    {
      side: 'height',
      from: [nearX, farY, min[2]] as Vector,
      to: [nearX, farY, max[2]] as Vector,
      length: max[2] - min[2],
    },
  ];
}

function pathWithTicks(start: ScreenPoint, end: ScreenPoint): string {
  const length = Math.hypot(end.x - start.x, end.y - start.y);
  const acrossX = (-(end.y - start.y) / length) * HALF_TICK_PX;
  const acrossY = ((end.x - start.x) / length) * HALF_TICK_PX;

  const tick = ({ x, y }: ScreenPoint) =>
    line({ x: x - acrossX, y: y - acrossY }, { x: x + acrossX, y: y + acrossY });

  return line(start, end) + tick(start) + tick(end);
}

function line(from: ScreenPoint, to: ScreenPoint): string {
  return `M${from.x.toFixed(1)} ${from.y.toFixed(1)}L${to.x.toFixed(1)} ${to.y.toFixed(1)}`;
}
