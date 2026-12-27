/** The open import of a step: its draft, kept fresh, and what would be lost on leaving. */
import { Signal, computed, effect, inject, signal, untracked } from '@angular/core';

import { protectChanges } from '../../../shared/ui/surface/leave-page';
import { DraftStore } from '../data/draft-store';
import { ImportsApi } from '../data/imports-api';
import { isBeingRead } from '../text/status-words';

const WHILE_READING_MS = 2_000;

const OTHERWISE_MS = 30_000;

/** For a constructor or field initialiser of a page. */
export function injectImportDraft(importId: Signal<string>): Signal<DraftStore | null> {
  const api = inject(ImportsApi);
  const stored = signal<DraftStore | null>(null);
  const isReading = computed(() => {
    const detail = stored()?.detail();

    return !!detail && isBeingRead(detail.status);
  });

  effect((onCleanup) => {
    const id = importId();
    const store = untracked(() => new DraftStore(api, id));

    stored.set(store);
    onCleanup(() => store.destroy());
  });

  effect((onCleanup) => {
    const store = stored();
    const timer = setInterval(
      () => {
        if (store && !store.hasUnsaved()) {
          store.load();
        }
      },
      isReading() ? WHILE_READING_MS : OTHERWISE_MS,
    );

    onCleanup(() => clearInterval(timer));
  });

  protectChanges(() => {
    const store = stored();
    const isLost = !!store && (!!store.notSaved() || store.conflicts().length > 0);

    return isLost ? 'Your last changes aren’t saved.' : null;
  });

  return stored.asReadonly();
}
