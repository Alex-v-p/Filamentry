/**
 * The three answers of "Fits filament on hand". The number on the line of the filters and the
 * sections read the same one.
 */
import { Injectable, effect, inject, signal, untracked } from '@angular/core';

import { ApiClient } from '../../../core/api/api-client';
import type { components } from '../../../core/api/generated/api';
import type { Resource } from '../../../core/data/resource';
import type { LibraryAddress } from '../data/library-address';
import type { LibraryQuestion } from '../data/library-query';
import { LibraryStore } from '../data/library-store';
import { createCatalogueAnswer } from '../filters/catalogue-answer';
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
}

/** Keeps the answer on the question of this page. Call in an injection context. */
export function askFits(address: LibraryAddress): Resource<FitsAnswer> {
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
