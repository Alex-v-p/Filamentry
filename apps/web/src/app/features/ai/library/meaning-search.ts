import { Signal, computed, inject } from '@angular/core';
import { catchError, map, of, timeout } from 'rxjs';

import { AiState } from '../../../core/ai/ai-state';
import { ApiClient } from '../../../core/api/api-client';
import { createResource } from '../../../core/data/resource';
import { BUILT_PAGES } from '../../../core/shell/built-pages';

const MEANING_LIMIT_MS = 5000;

/** Starts independently of the normal library list, and is cancelled with it when leaving. */
export function injectMeaningSearch(words: Signal<string>) {
  const ai = inject(AiState);
  const api = inject(ApiClient);

  const question = computed(() => {
    const text = words();

    return BUILT_PAGES.searchByMeaning && ai.meaning() && text && [...text].length <= 200
      ? text
      : undefined;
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
        !request.busy() &&
        !!answer &&
        (answer.result === null || answer.result.state === 'no_answer')
      );
    }),
    retry: () => request.reload(),
  };
}
