/** The viewer's public types. Free of three.js, so that importing them loads nothing. */

export type MeshFormat = 'glb' | 'stl';

export type NamedView = 'iso' | 'front' | 'back' | 'left' | 'right' | 'top' | 'bottom';

export type CompareMode = 'side_by_side' | 'overlay';

/** CSS colours from the theme. `background: null` lets the page show through. */
export interface ViewerColors {
  background: string | null;
  model: string;
  highlight: string;
  comparison: string;
}

export interface ViewerOptions {
  colors: ViewerColors;
  /** The browser took the graphics context away; the picture returns if it gives it back. */
  onContextLost?: () => void;
}

export interface MeshComponent {
  id: string;
  /** `null` when the file gives no name. */
  name: string | null;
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
}

/** The file could not be read as a mesh. */
export class InvalidMeshError extends Error {
  override readonly name = 'InvalidMeshError';
}
