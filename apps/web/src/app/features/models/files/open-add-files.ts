/**
 * Entry of Add files (slice S5a), which another slice builds. Until then the page shows no control that leads here.
 */
import type { SurfaceRef, Surfaces } from '../../../shared/ui/surface';

export const ADD_FILES_IS_BUILT = false;

export interface AddFilesData {
  modelId: string;

  /** Where they belong at first; null is the whole model. */
  revisionId: string | null;
}

export function openAddFiles(_surfaces: Surfaces, _data: AddFilesData): SurfaceRef<void> | null {
  return null;
}
