/** Camera and layout arithmetic for a Z-up world. No three.js, no GPU. */

import type { CompareMode, NamedView } from './viewer-types';

export type Vector = readonly [x: number, y: number, z: number];

export interface Viewport {
  x: number;
  /** From the bottom, as WebGL counts. */
  y: number;
  width: number;
  height: number;
}

const FIT_MARGIN = 1.1;

// Exactly vertical would leave the camera without a "right" direction.
const MAX_ELEVATION = Math.PI / 2 - 0.001;

/** Where the camera is, seen from the model. Front looks along +Y. */
const VIEW_DIRECTIONS: Record<NamedView, Vector> = {
  iso: [1, -1, 0.8],
  front: [0, -1, 0],
  back: [0, 1, 0],
  left: [-1, 0, 0],
  right: [1, 0, 0],
  top: [0, -0.001, 1],
  bottom: [0, -0.001, -1],
};

export function viewDirection(view: NamedView): Vector {
  const [x, y, z] = VIEW_DIRECTIONS[view];
  const length = Math.hypot(x, y, z);

  return [x / length, y / length, z / length];
}

/** Distance at which a sphere fits in the narrower of the two viewing angles. */
export function fitDistance(radius: number, verticalFovDegrees: number, aspect: number): number {
  const vertical = (verticalFovDegrees * Math.PI) / 360;
  const horizontal = Math.atan(Math.tan(vertical) * aspect);

  return (radius / Math.sin(Math.min(vertical, horizontal))) * FIT_MARGIN;
}

/** Turns the camera around the target; `offset` is camera minus target. */
export function orbit(offset: Vector, azimuthRadians: number, elevationRadians: number): Vector {
  const [x, y, z] = offset;
  const distance = Math.hypot(x, y, z);
  const azimuth = Math.atan2(y, x) + azimuthRadians;
  const elevation = Math.min(
    MAX_ELEVATION,
    Math.max(-MAX_ELEVATION, Math.asin(z / distance) + elevationRadians),
  );
  const flat = distance * Math.cos(elevation);

  return [flat * Math.cos(azimuth), flat * Math.sin(azimuth), distance * Math.sin(elevation)];
}

/** One area, or two for side by side: next to each other when wide, stacked when tall. */
export function viewports(
  width: number,
  height: number,
  comparison: CompareMode | null,
): Viewport[] {
  if (comparison !== 'side_by_side') {
    return [{ x: 0, y: 0, width, height }];
  }

  if (width >= height) {
    const half = Math.floor(width / 2);

    return [
      { x: 0, y: 0, width: half, height },
      { x: half, y: 0, width: width - half, height },
    ];
  }

  const half = Math.floor(height / 2);

  // The first one goes on top.
  return [
    { x: 0, y: height - half, width, height: half },
    { x: 0, y: 0, width, height: height - half },
  ];
}
