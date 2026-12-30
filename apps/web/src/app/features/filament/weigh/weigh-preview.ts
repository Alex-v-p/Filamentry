/**
 * The server's answer for what is in the fields, asked 250 ms after the last change. An older
 * answer is dropped, and nothing is worked out here (D4, "Weigh").
 */
import { Signal, computed, effect, inject, signal, untracked } from '@angular/core';
import { Subscription } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import { EMPTY_SPOOL_WEIGHT, SCALE_WEIGHT, readGrams } from './grams-entry';
import { WeighValues, previewRequest } from './weigh-form';
import type { WeighPreview, WeighRequest } from './weigh-types';

export const ASK_AFTER_MS = 250;

/** Questions and notes wait longer, so that they don't flicker while typing. */
export const SHOW_QUESTION_AFTER_MS = 500;

const REFRESH_MS = 30_000;

export interface PreviewQuery {
  spoolId: string;

  body: WeighRequest;
}

/** Null while there is no spool or no usable weight. */
export function previewQuery(values: WeighValues | null): PreviewQuery | null {
  if (
    !values?.spoolId ||
    readGrams(values.weight, SCALE_WEIGHT).value === null ||
    readGrams(values.tare, EMPTY_SPOOL_WEIGHT).problem
  ) {
    return null;
  }

  return { spoolId: values.spoolId, body: previewRequest(values) };
}

interface Answer {
  key: string;

  /** Null when the server gave none. */
  preview: WeighPreview | null;
}

export interface LivePreview {
  /** Null while there is nothing for the values in the fields. */
  readonly preview: Signal<WeighPreview | null>;

  /** True from a change of what is asked until the server answered or failed. */
  readonly isLoading: Signal<boolean>;

  /** A question that the server came back with when saving. One about another spool is dropped. */
  replace(preview: WeighPreview): void;

  refresh(): void;
}

/**
 * `typed` is the text of the weight, which starts the longer wait for a question. Call in an
 * injection context.
 */
export function createLivePreview(
  query: Signal<PreviewQuery | null>,
  typed: Signal<string>,
): LivePreview {
  const api = inject(ApiClient);
  const answer = signal<Answer | null>(null);
  const isQuiet = signal(true);
  const round = signal(0);
  const key = computed(() => {
    const wanted = query();

    return wanted === null ? null : JSON.stringify(wanted);
  });

  effect((onCleanup) => {
    typed();
    isQuiet.set(false);

    const timer = setTimeout(() => isQuiet.set(true), SHOW_QUESTION_AFTER_MS);

    onCleanup(() => clearTimeout(timer));
  });

  effect((onCleanup) => {
    const wanted = key();

    round();

    if (wanted === null) {
      answer.set(null);
      return;
    }

    let request: Subscription | null = null;
    const timer = setTimeout(() => {
      const { spoolId, body } = untracked(query)!;

      request = api
        .post('/api/v1/filament/spools/{spool_id}/weigh-ins/preview', {
          path: { spool_id: spoolId },
          body,
        })
        .subscribe({
          next: (preview) => answer.set({ key: wanted, preview }),
          // Without a connection there is no result; the number can still be saved.
          error: () => answer.set({ key: wanted, preview: null }),
        });
    }, ASK_AFTER_MS);

    onCleanup(() => {
      clearTimeout(timer);
      request?.unsubscribe();
    });
  });

  // A plan can be accepted, or a print end, while the panel stays open.
  effect((onCleanup) => {
    const timer = setInterval(() => round.update((count) => count + 1), REFRESH_MS);

    onCleanup(() => clearInterval(timer));
  });

  const preview = computed(() => {
    const found = answer();

    if (!found?.preview || found.key !== key()) {
      return null;
    }

    return found.preview.question !== null && !isQuiet() ? null : found.preview;
  });

  return {
    preview,
    isLoading: computed(() => key() !== null && answer()?.key !== key()),
    replace(replacement) {
      const wanted = untracked(key);

      if (wanted !== null && untracked(query)?.spoolId === replacement.spool.id) {
        answer.set({ key: wanted, preview: replacement });
        isQuiet.set(true);
      }
    },
    refresh: () => round.update((count) => count + 1),
  };
}
