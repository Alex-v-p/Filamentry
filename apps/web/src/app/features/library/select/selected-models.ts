/** The names, tags and collections of models that a dialog is about to change. */
import { Injectable, inject } from '@angular/core';
import { Observable, map, of, switchMap } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import { LibraryStore } from '../data/library-store';
import type { ModelSummary } from '../data/library-types';

export type SelectableModel = Pick<
  ModelSummary,
  'id' | 'name' | 'favourite' | 'tags' | 'collections'
>;

/** The most the list gives in one request. */
const MODELS_PER_REQUEST = 200;

@Injectable({ providedIn: 'root' })
export class SelectedModels {
  private readonly api = inject(ApiClient);

  private readonly store = inject(LibraryStore);

  /**
   * In the order of `modelIds`. Those that are on screen or `given` cost nothing; for the others
   * the list is read until they are all found. A model that isn't in the library any more is left
   * out here, and the server names it when it is changed.
   */
  load(
    modelIds: readonly string[],
    given: readonly SelectableModel[] = [],
  ): Observable<SelectableModel[]> {
    const known = new Map<string, SelectableModel>();

    for (const model of [...given, ...this.store.models()]) {
      known.set(model.id, model);
    }

    const inOrder = () =>
      modelIds.map((id) => known.get(id)).filter((model) => model !== undefined);

    if (modelIds.every((id) => known.has(id))) {
      return of(inOrder());
    }

    return this.readFrom(0, modelIds, known).pipe(map(inOrder));
  }

  private readFrom(
    offset: number,
    wanted: readonly string[],
    known: Map<string, SelectableModel>,
  ): Observable<unknown> {
    const query = { offset, limit: MODELS_PER_REQUEST };

    return this.api.get('/api/v1/catalogue/models', { query }).pipe(
      switchMap((page) => {
        for (const model of page.items) {
          known.set(model.id, model);
        }

        const next = offset + page.items.length;
        const isDone =
          page.items.length === 0 || next >= page.total || wanted.every((id) => known.has(id));

        return isDone ? of(null) : this.readFrom(next, wanted, known);
      }),
    );
  }
}
