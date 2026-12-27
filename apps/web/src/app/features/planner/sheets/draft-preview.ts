/**
 * "With these changes" for a picker that isn't saved yet (D5, "Previews"): 0.5 s after the last
 * change, 10 s at most. It stores nothing.
 */
import { Signal, computed, effect, inject, signal, untracked } from '@angular/core';
import { Subscription, timeout } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import type { components } from '../../../core/api/generated/api';
import type { DraftChange } from '../messages/draft-changes';

export type PreviewView = components['schemas']['PreviewView'];

export const PREVIEW_DELAY_MS = 500;

const PREVIEW_LIMIT_MS = 10_000;

interface PreviewState {
  isBusy: boolean;
  view: PreviewView | null;
  tookTooLong: boolean;
}

export interface DraftPreview {
  readonly isBusy: Signal<boolean>;
  readonly tookTooLong: Signal<boolean>;
  readonly headline: Signal<string | null>;
  /** Set when there is no plan with these changes. */
  readonly noPlan: Signal<PreviewView['no_plan']>;
}

const IDLE: PreviewState = { isBusy: false, view: null, tookTooLong: false };

export function createDraftPreview(changes: () => DraftChange[]): DraftPreview {
  const api = inject(ApiClient);
  const state = signal<PreviewState>(IDLE);

  // By content, so that a plan that is read again doesn't start it again.
  const key = computed(() => JSON.stringify(changes()));

  effect((onCleanup) => {
    const list = JSON.parse(key()) as DraftChange[];
    let request: Subscription | undefined;

    untracked(() => state.set(list.length > 0 ? { ...IDLE, isBusy: true } : IDLE));

    if (list.length === 0) {
      return;
    }

    const timer = setTimeout(() => {
      request = api
        .post('/api/v1/planner/previews', { body: { change: { kind: 'draft', changes: list } } })
        .pipe(timeout(PREVIEW_LIMIT_MS))
        .subscribe({
          next: (view) =>
            state.set({ isBusy: false, view, tookTooLong: view.took_too_long === true }),
          // Without an answer the choice can still be saved.
          error: () => state.set({ isBusy: false, view: null, tookTooLong: true }),
        });
    }, PREVIEW_DELAY_MS);

    onCleanup(() => {
      clearTimeout(timer);
      request?.unsubscribe();
    });
  });

  return {
    isBusy: computed(() => state().isBusy),
    tookTooLong: computed(() => state().tookTooLong),
    headline: computed(() => state().view?.headline ?? null),
    noPlan: computed(() => state().view?.no_plan ?? null),
  };
}
