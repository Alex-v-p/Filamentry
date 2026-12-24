/**
 * A change of filter or sort that failed keeps the rows that were there, so the address goes back
 * to them and a message offers to try again (D0, "Lists"). Without a step to go back to, as when
 * it fails a second time, the message reads again what the address asks for.
 */
import { inject } from '@angular/core';

import { Toasts } from '../../../shared/ui/toast';
import type { LibraryAddress } from '../data/library-address';

/** Call in an injection context; the result goes on `(stepFailed)` of `app-load-state`. */
export function injectStepFailed(address: LibraryAddress, reload: () => void): () => void {
  const toasts = inject(Toasts);

  return () => {
    const retry = address.undoStep() ?? reload;

    toasts.error('The list didn’t load.', { action: { label: 'Try again', run: retry } });
  };
}
