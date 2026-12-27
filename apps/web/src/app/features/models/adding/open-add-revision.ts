/** Entry of "Add a revision", from the address of the page. */
import type { SurfaceRef, Surfaces } from '../../../shared/ui/surface';
import { openAddDrawer } from './add-drawer';

export const ADD_REVISION_IS_BUILT = true;

export interface AddRevisionData {
  modelId: string;

  /** The part the revision joins: the only one of a simple model. */
  partId: string | null;
}

export function openAddRevision(
  surfaces: Surfaces,
  data: AddRevisionData,
): SurfaceRef<void> | null {
  // The server knows the part from the model and the shapes, so it isn't sent.
  return openAddDrawer(surfaces, {
    purpose: 'revision',
    modelId: data.modelId,
  });
}
