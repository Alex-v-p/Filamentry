/** Entry of "Add files", from the address of the page and from a revision's menu. */
import type { SurfaceRef, Surfaces } from '../../../shared/ui/surface';
import { openAddDrawer } from '../adding/add-drawer';

export const ADD_FILES_IS_BUILT = true;

export interface AddFilesData {
  modelId: string;

  /** Where they belong at first; null is the whole model. */
  revisionId: string | null;
}

export function openAddFiles(surfaces: Surfaces, data: AddFilesData): SurfaceRef<void> | null {
  return openAddDrawer(surfaces, {
    purpose: 'files',
    modelId: data.modelId,
    revisionId: data.revisionId,
  });
}
