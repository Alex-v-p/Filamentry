/** Entry of Print again and Plan a print: a drawer over the model page (docs/design/D2.md). */
import type { SurfaceRef, Surfaces } from '../../../shared/ui/surface';
import { PrintDrawer } from './print-drawer';

export const PRINT_AGAIN_IS_BUILT = true;

export interface PrintAgainData {
  modelId: string;

  /** `rev`, `spool` and `copies` of the address. */
  query: Readonly<Record<string, string>>;
}

export function openPrintAgain(surfaces: Surfaces, data: PrintAgainData): SurfaceRef<void> {
  return surfaces.open<PrintDrawer, PrintAgainData>(PrintDrawer, {
    kind: 'drawer',
    title: 'Print again',
    data,
  });
}
