/**
 * The three answers of "Fits filament on hand". The number on the line of the filters and the
 * sections read the same one.
 */
import { Injectable, effect, inject, signal, untracked } from '@angular/core';

import { ApiClient } from '../../../core/api/api-client';
import type { components } from '../../../core/api/generated/api';
import type { LibraryAddress } from '../data/library-address';
import { DeviceCopy } from '../data/device-copy';
import { fitsChoiceKey, withFits } from '../data/kept-facts';
import type { CatalogueQuery, LibraryQuestion } from '../data/library-query';
import { LibraryStore } from '../data/library-store';
import { CatalogueAnswer, createCatalogueAnswer } from '../filters/catalogue-answer';
import type { MaterialVerdict } from './fit-words';

export type FitsAnswer = components['schemas']['FitsAnswer'];

export type FitRow = components['schemas']['FitRow'];

@Injectable({ providedIn: 'root' })
export class FitResults {
  private readonly api = inject(ApiClient);

  readonly question = signal<LibraryQuestion | null>(null);

  readonly answer = createCatalogueAnswer<FitsAnswer>(
    this.question,
    inject(LibraryStore),
    (query) => this.api.get('/api/v1/catalogue/fits', { query }),
  );

  constructor() {
    const deviceCopy = inject(DeviceCopy);

    // Every answer is kept, to show when Filamentry can't be reached.
    effect(() => {
      const data = this.answer.data();
      const loadedFor = this.answer.loadedFor();
      const at = this.answer.updatedAt();

      if (data && loadedFor && at !== null) {
        const query = JSON.parse(loadedFor) as CatalogueQuery;
        const choice = fitsChoiceKey(query.fits_on_hand!, !!query.loaded_only);

        untracked(() => deviceCopy.keepFacts((facts) => withFits(facts, choice, data, at)));
      }
    });
  }
}

/** Keeps the answer on the question of this page. Call in an injection context. */
export function askFits(address: LibraryAddress): CatalogueAnswer<FitsAnswer> {
  const results = inject(FitResults);

  effect(() => {
    const question = address.question();
    const isAsked = !!question?.filters.fits;

    untracked(() => results.question.set(isAsked ? question : null));
  });

  return results.answer;
}

/** Puts every model that was checked again in the section of its new verdict. */
export function withVerdicts(answer: FitsAnswer, verdicts: readonly MaterialVerdict[]): FitsAnswer {
  const fresh = new Map(verdicts.map((verdict) => [verdict.model_id, verdict]));
  const rows = [...answer.fits, ...answer.cannot_judge, ...answer.does_not_fit].map((row) => ({
    ...row,
    verdict: fresh.get(row.model.id) ?? row.verdict,
  }));
  const inState = (state: MaterialVerdict['state']) =>
    rows.filter((row) => row.verdict.state === state);

  return {
    fits: inState('fits'),
    cannot_judge: inState('cannot_judge'),
    does_not_fit: inState('does_not_fit'),
  };
}
