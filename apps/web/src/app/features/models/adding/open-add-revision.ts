/**
 * Entry of Add a revision (slice S5a), which another slice builds. Until then the page shows no control that leads here.
 */
import type { SurfaceRef, Surfaces } from '../../../shared/ui/surface';

export const ADD_REVISION_IS_BUILT = false;

export interface AddRevisionData {
  modelId: string;

  /** The part the revision joins: the only one of a simple model. */
  partId: string | null;
}

export function openAddRevision(
  _surfaces: Surfaces,
  _data: AddRevisionData,
): SurfaceRef<void> | null {
  return null;
}
