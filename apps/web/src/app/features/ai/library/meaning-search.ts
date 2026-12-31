import { DestroyRef, Signal, computed, inject, signal } from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { catchError, finalize, map, of, timeout } from 'rxjs';

import { AiState } from '../../../core/ai/ai-state';
import { ApiClient } from '../../../core/api/api-client';
import { createResource } from '../../../core/data/resource';
import { withAnswerLimit } from '../../../core/saves/answer-limit';
import { Connection } from '../../../core/shell/connection';
import { BUILT_PAGES } from '../../../core/shell/built-pages';

const MEANING_LIMIT_MS = 5000;

/** Starts independently of the normal library list, and is cancelled with it when leaving. */
export function injectMeaningSearch(words: Signal<string>) {
  const ai = inject(AiState);
  const api = inject(ApiClient);

  const offline = inject(Connection).isOffline;
  const destroy = inject(DestroyRef);
  const checking = signal(false);
  const text = computed(() => {
    const value = words();

    return BUILT_PAGES.searchByMeaning && value && [...value].length <= 200 ? value : undefined;
  });
  const question = computed(() => (ai.meaning() ? text() : undefined));
  const knownOutage = computed(() => {
    const settings = ai.settings.data();
    return (
      !!text() &&
      !offline() &&
      !!settings?.ai_on &&
      settings.meaning_on &&
      settings.node.state === 'unreachable'
    );
  });

  const request = createResource({
    params: question,
    load: (text) =>
      api.post('/api/v1/ai/meaning', { body: { question: text } }).pipe(
        timeout({ first: MEANING_LIMIT_MS }),
        catchError(() => of(null)),
        map((result) => ({ text, result })),
      ),
  });

  const current = computed(() => {
    const answer = request.data();

    return answer?.text === question() ? answer : undefined;
  });

  return {
    result: computed(() => current()?.result),
    didNotAnswer: computed(() => {
      const answer = current();

      return (
        knownOutage() ||
        (!request.busy() &&
          !!answer &&
          (answer.result === null || answer.result.state === 'no_answer'))
      );
    }),
    checking,
    retry: () => {
      if (!knownOutage()) {
        request.reload();
        return;
      }

      if (checking()) {
        return;
      }

      checking.set(true);
      withAnswerLimit(api.post('/api/v1/ai/status/check'))
        .pipe(
          takeUntilDestroyed(destroy),
          catchError(() => of(null)),
          finalize(() => checking.set(false)),
        )
        .subscribe(() => ai.refresh());
    },
  };
}
