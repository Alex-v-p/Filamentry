/** The viewer's public types. Free of three.js, so that importing them loads nothing. */

import type { DimensionLine } from './dimension-lines';
import type { ShapeColours } from './shape-colour';

export type NamedView = 'iso' | 'front' | 'back' | 'left' | 'right' | 'top' | 'bottom';

/** `primary` and `comparison` show one of the two where both would stand in the overlay. */
export type CompareMode = 'side_by_side' | 'overlay' | 'primary' | 'comparison';

/**
 * How the shapes of one file stand (docs/design/D2.md, "3D view"; D10.md, "Viewer").
 *
 * - `as_saved`: where the file puts them.
 * - `plates`: every plate side by side, in this order.
 * - `one_plate`: as they lie on the bed.
 * - `all_parts`: every piece laid out beside the others, by size.
 * - `assembled`, `taken_apart`: only when the file says how the parts fit together. Without that
 *   they fall back to `all_parts`.
 */
export type ViewLayout =
  | { kind: 'as_saved' }
  | { kind: 'plates'; order: readonly string[] }
  | { kind: 'one_plate'; plate: string }
  | { kind: 'all_parts' }
  | { kind: 'assembled' }
  | { kind: 'taken_apart' };

export const AS_SAVED: ViewLayout = { kind: 'as_saved' };

/** CSS colours from the theme. */
export interface ViewerColors {
  model: string;
  highlight: string;
  holes: string;
}

export interface ViewerOptions {
  colors: ViewerColors;

  /** False with reduced motion: the camera and the parts then jump. */
  mayAnimate?: () => boolean;

  /** The browser took the graphics context away, or gave it back. */
  onContextLost?: () => void;
  onContextRestored?: () => void;

  /** A click on a shape, or beside all of them. */
  onPick?: (id: string | null) => void;

  /** Where the dimension lines are now, in pixels of the canvas. */
  onDimensions?: (lines: readonly DimensionLine[]) => void;
}

/** What the owner looks at, apart from the camera. */
export interface Presentation {
  /** Millimetres per unit of the file; `null` when nobody knows, and then nothing is measured. */
  factor: number | null;

  layout: ViewLayout;

  /** Object keys of the shapes that take part; `null` is all of them. */
  shown: readonly string[] | null;

  dimensions: boolean;

  holes: boolean;

  /** Filament colours of the shapes. Left out, every shape is neutral grey, as in Compare. */
  colours?: readonly ShapeColours[];

  /** Pixels at the bottom that lie under the buttons: a fitted model stands above them. */
  roomBelow: number;
}

export interface MeshComponent {
  id: string;
  /** `null` when the file gives no name. */
  name: string | null;
  /** Which object of the file it is; copies share it. `null` in older previews. */
  objectKey: string | null;
  plate: string | null;
  visible: boolean;
  highlighted: boolean;
}

export interface MeshInfo {
  /** Bounding box in the file's own units, Z up. */
  size: { x: number; y: number; z: number };
  /** `null` when the file does not say. */
  unit: 'mm' | null;
  /** The preview has fewer triangles than the original. */
  simplified: boolean;
  componentCount: number;
  /** The file says how every part fits together. */
  canAssemble: boolean;
  /** The preview holds the open edges, so the holes can be shown. */
  hasHoleEdges: boolean;
}

/** The file could not be read as a mesh. */
export class InvalidMeshError extends Error {
  override readonly name = 'InvalidMeshError';
}
