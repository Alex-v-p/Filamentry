/** What a page tells the 3D view about the file it shows. The view asks the server only for the mesh. */

import type { ShapeColours } from '../../../shared/viewer/shape-colour';

/** Whether there is a shape to load at all, and why not. */
export type FileStanding =
  | { kind: 'readable' }
  /** STEP, PDF, a photo: kept with the model, never opened (G8.8). */
  | { kind: 'not_opened' }
  /** Larger than the server may read (G8.9). Sizes in bytes; `null` when it isn't known. */
  | { kind: 'too_big'; unpackedBytes: number | null; limitBytes: number | null }
  /** The disk with the stored files is away (G8.7). `since` is an instant. */
  | { kind: 'unreachable'; since: string | null }
  /** Only a link, or only a .gcode. The page says what to do, in the `emptyView` slot. */
  | { kind: 'no_shape' };

/** The mesh with every triangle of the original. */
export interface FullMesh {
  triangles: number;
  bytes: number;
}

export interface ModelViewSource {
  /** "Split Ethernet sleeve, revision b": names the picture and the view. */
  title: string;

  fileId: string;

  fileName: string;

  standing: FileStanding;

  /** The saved picture; it shows until the 3D view is there, and when it can't be. */
  pictureUrl: string | null;

  /** `null` when the normal preview already holds everything, or nobody knows more. */
  full: FullMesh | null;

  /** Open places in the surface: 0 for a sound shape, `null` when it wasn't counted. */
  holeCount: number | null;

  /** Nobody chose a unit and the file has none, so its numbers are taken for millimetres. */
  isUnitAssumed: boolean;

  /** What is known of the filament colours; left out, every shape is neutral grey. */
  colours?: readonly ShapeColours[];
}

/** What only the page can do. It names the ones it offers; the others get no button. */
export type ViewAction =
  'download' | 'add_file' | 'check_again' | 'read_again' | 'use_mm' | 'use_inches';

export interface ViewShape {
  id: string;
  /** "Left half", or "Shape 2" when the file gives no name. */
  name: string;
  objectKey: string | null;
  plate: string | null;
  isShown: boolean;
  isHighlighted: boolean;
}
