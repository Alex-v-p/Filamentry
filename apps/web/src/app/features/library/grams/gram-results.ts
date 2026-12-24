/**
 * The rows of "Filament needed". The line under the title and the rows read the same answer.
 */
import { Injectable, effect, inject, signal, untracked } from '@angular/core';

import { ApiClient } from '../../../core/api/api-client';
import type { components } from '../../../core/api/generated/api';
import type { Resource } from '../../../core/data/resource';
import { createCatalogueAnswer } from '../filters/catalogue-answer';
import type { LibraryAddress } from '../data/library-address';
import type { LibraryQuestion } from '../data/library-query';
import { LibraryStore } from '../data/library-store';

export type GramsAnswer = components['schemas']['GramsAnswer'];

@Injectable({ providedIn: 'root' })
export class GramResults {
  private readonly api = inject(ApiClient);

  readonly question = signal<LibraryQuestion | null>(null);

  readonly answer = createCatalogueAnswer<GramsAnswer>(
    this.question,
    inject(LibraryStore),
    (query) => this.api.get('/api/v1/catalogue/grams', { query }),
  );
}

/** Keeps the answer on the question of this page. Call in an injection context. */
export function askGrams(address: LibraryAddress): Resource<GramsAnswer> {
  const results = inject(GramResults);

  effect(() => {
    const question = address.question();
    const isAsked = !!question?.filters.maxg;

    untracked(() => results.question.set(isAsked ? question : null));
  });

  return results.answer;
}
