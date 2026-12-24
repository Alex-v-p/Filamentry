/** Reads the models of a list, as many as the page shows. */
import { Observable, forkJoin, map, of, switchMap } from 'rxjs';

import type { ApiClient } from '../../../core/api/api-client';
import type { CatalogueQuery } from './library-query';
import type { CatalogueList } from './library-types';

/** The most the list gives in one request. */
const MOST_PER_REQUEST = 200;

/** Beyond 200 shown, the list takes more than one request. */
export function loadList(
  api: ApiClient,
  query: CatalogueQuery,
  shown: number,
): Observable<CatalogueList> {
  const page = (offset: number) =>
    api.get('/api/v1/catalogue/models', {
      query: { ...query, offset, limit: Math.min(MOST_PER_REQUEST, shown - offset) },
    });

  return page(0).pipe(
    switchMap((first) => {
      const offsets = [];

      for (
        let offset = MOST_PER_REQUEST;
        offset < Math.min(shown, first.total);
        offset += MOST_PER_REQUEST
      ) {
        offsets.push(offset);
      }

      if (offsets.length === 0) {
        return of(first);
      }

      return forkJoin(offsets.map(page)).pipe(
        map((rest) => ({
          ...first,
          items: [...first.items, ...rest.flatMap((answer) => answer.items)],
        })),
      );
    }),
  );
}
