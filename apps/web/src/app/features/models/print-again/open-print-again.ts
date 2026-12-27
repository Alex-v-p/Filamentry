/**
 * Entry of Print again and Plan a print (slice S5b), which another slice builds. Until then the page shows no control that leads here.
 */
import type { SurfaceRef, Surfaces } from '../../../shared/ui/surface';

export const PRINT_AGAIN_IS_BUILT = false;

export interface PrintAgainData {
  modelId: string;

  /** `rev`, `spool` and `copies` of the address. */
  query: Readonly<Record<string, string>>;
}

export function openPrintAgain(
  _surfaces: Surfaces,
  _data: PrintAgainData,
): SurfaceRef<void> | null {
  return null;
}
