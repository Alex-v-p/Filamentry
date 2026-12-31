/**
 * A change of filter or sort that failed keeps the rows that were there, so the address goes back
 * to them and a message offers to try again (D0, "Lists"). Without a step to go back to, as when
 * it fails a second time, the message reads again what the address asks for. That message comes
 * once per question, not for every retry by itself, and not while the page says it itself.
 */
import { inject } from '@angular/core';

import { Toasts } from '../../../shared/ui/toast';
import type { LibraryAddress } from '../data/library-address';
import { askedNow } from './shown-answers';

/** Call in an injection context; the result goes on `(stepFailed)` of `app-load-state`. */
export function injectStepFailed(
  address: LibraryAddress,
  reload: () => void,
  isSaidOnPage: () => boolean = () => false,
): () => void {
  const toasts = inject(Toasts);

  /** The question whose failure without a step was last said. */
  let said: string | null = null;

  return () => {
    const undone = address.undoStep();
    const asked = askedNow(address);

    if (!undone && (isSaidOnPage() || (said !== null && said === asked))) {
      return;
    }

    said = undone ? null : asked;

    const retry = () => {
      said = null;
      (undone ?? reload)();
    };

    toasts.error('The list didn’t load.', { action: { label: 'Try again', run: retry } });
  };
}
