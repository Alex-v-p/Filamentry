/** What a slot change would do, asked shortly after the latest choice. */
import { Signal, computed, effect, inject, signal } from '@angular/core';

import { ApiClient } from '../../../core/api/api-client';
import type { SlotChangeRequest, SlotPreview } from './slot-types';

const PREVIEW_AFTER_MS = 250;

export interface LiveSlotPreview {
  /** The latest answer; null without one. */
  readonly answer: Signal<SlotPreview | null>;

  /** Drops an answer that says nothing about the new choice. */
  forget(): void;

  /** Asks the same again, when what it was worked out from has changed. */
  refresh(): void;
}

/** Call in an injection context. */
export function createSlotPreview(request: Signal<SlotChangeRequest | null>): LiveSlotPreview {
  const api = inject(ApiClient);
  const answer = signal<SlotPreview | null>(null);
  const round = signal(0);

  // As text, so that a request with the same values isn't sent again.
  const body = computed(() => {
    const wanted = request();

    return wanted ? JSON.stringify(wanted) : null;
  });

  effect((onCleanup) => {
    const wanted = body();

    round();

    if (wanted === null) {
      answer.set(null);
      return;
    }

    let asked: { unsubscribe(): void } | null = null;
    const timer = setTimeout(() => {
      asked = api.post('/api/v1/filament/slots/preview', { body: JSON.parse(wanted) }).subscribe({
        next: (preview) => answer.set(preview),
        error: () => answer.set(null),
      });
    }, PREVIEW_AFTER_MS);

    onCleanup(() => {
      clearTimeout(timer);
      asked?.unsubscribe();
    });
  });

  return {
    answer,
    forget: () => answer.set(null),
    refresh: () => round.update((count) => count + 1),
  };
}
