/** "What this does": asked again 300 ms after the last change; an older answer never wins. */
import { DestroyRef, Signal, computed, effect, inject, signal, untracked } from '@angular/core';
import { Observable, firstValueFrom } from 'rxjs';

import { withAnswerLimit } from '../../../core/saves/answer-limit';
import type { ResultEffect } from './api-types';

const AFTER_CHANGE_MS = 300;

export interface PreviewRequest {
  /** Null: there is nothing to work out. */
  body: Signal<unknown>;

  send: () => Observable<ResultEffect>;
}

export interface EffectPreview {
  /** Null while the answer for what is in the fields isn't there yet. */
  readonly effect: Signal<ResultEffect | null>;

  /** For the main button: the answer for what is in the fields right now. */
  now(): Promise<ResultEffect | null>;
}

/** Call in an injection context. */
export function createEffectPreview({ body, send }: PreviewRequest): EffectPreview {
  const answer = signal<{ key: string; effect: ResultEffect | null } | null>(null);
  const key = computed(() => (body() === null ? null : JSON.stringify(body())));
  let asked = 0;

  async function ask(forKey: string): Promise<ResultEffect | null> {
    const number = ++asked;
    let found: ResultEffect | null;

    try {
      found = await firstValueFrom(withAnswerLimit(send()));
    } catch {
      // What can't be worked out is left out; saving says why.
      found = null;
    }

    if (number === asked) {
      answer.set({ key: forKey, effect: found });
    }

    return found;
  }

  effect((onCleanup) => {
    const forKey = key();

    if (forKey === null) {
      asked += 1;
      untracked(() => answer.set(null));
      return;
    }

    const timer = setTimeout(() => void ask(forKey), AFTER_CHANGE_MS);

    onCleanup(() => clearTimeout(timer));
  });

  inject(DestroyRef).onDestroy(() => (asked += 1));

  return {
    effect: computed(() => {
      const known = answer();

      return known !== null && known.key === key() ? known.effect : null;
    }),
    now: () => {
      const forKey = key();
      const known = answer();

      if (forKey === null) {
        return Promise.resolve(null);
      }

      return known?.key === forKey ? Promise.resolve(known.effect) : ask(forKey);
    },
  };
}
