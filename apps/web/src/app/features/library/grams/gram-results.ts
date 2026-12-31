/**
 * The rows of "Filament needed". The line under the title and the rows read the same answer.
 */
import { Injectable, effect, inject, signal, untracked } from '@angular/core';

import { ApiClient } from '../../../core/api/api-client';
import type { components } from '../../../core/api/generated/api';
import { CatalogueAnswer, createCatalogueAnswer } from '../filters/catalogue-answer';
import type { LibraryAddress } from '../data/library-address';
import { DeviceCopy } from '../data/device-copy';
import { filamentKey, withGrams } from '../data/kept-facts';
import type { CatalogueQuery, LibraryQuestion } from '../data/library-query';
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

  constructor() {
    const deviceCopy = inject(DeviceCopy);

    // Every answer is kept, to show when Filamentry can't be reached.
    effect(() => {
      const data = this.answer.data();
      const loadedFor = this.answer.loadedFor();

      if (data && loadedFor) {
        const query = JSON.parse(loadedFor) as CatalogueQuery;
        const filament = filamentKey(query.materials ?? [], query.colours ?? []);

        const limit = String(query.max_grams);

        untracked(() => deviceCopy.keepFacts((facts) => withGrams(facts, filament, data, limit)));
      }
    });
  }
}

/** Keeps the answer on the question of this page. Call in an injection context. */
export function askGrams(address: LibraryAddress): CatalogueAnswer<GramsAnswer> {
  const results = inject(GramResults);

  effect(() => {
    const question = address.question();
    const isAsked = !!question?.filters.maxg;

    untracked(() => results.question.set(isAsked ? question : null));
  });

  return results.answer;
}
