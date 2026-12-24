/** What the page of one spool reads, kept fresh while it is open. */
import { inject, signal } from '@angular/core';
import { Observable, forkJoin, map } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import type { components } from '../../../core/api/generated/api';
import { keepFresh } from '../../../core/data/freshness';
import { createResource } from '../../../core/data/resource';

export const LINES_PER_STEP = 24;

/** The most lines one request can ask for. */
const MOST_PER_REQUEST = 200;

export interface HistoryAnswer {
  items: components['schemas']['HistoryLineOut'][];

  total: number;
}

/** Call in an injection context. */
export function createSpoolData(spoolId: () => string) {
  const api = inject(ApiClient);
  const lineCount = signal(LINES_PER_STEP);

  const page = createResource({
    params: spoolId,
    load: (id) => api.get('/api/v1/filament/spools/{spool_id}', { path: { spool_id: id } }),
  });

  const description = createResource({
    params: spoolId,
    load: (id) => api.get('/api/v1/spools/{spool_id}', { path: { spool_id: id } }),
  });

  /** The entry of Activity that "Undo the change" takes back; null when it can't be. */
  const emptyWeightUndo = createResource({
    params: spoolId,
    load: (id) =>
      api
        .get('/api/v1/activity', {
          query: { item_id: [id], action: ['spool.tare_corrected'], limit: 1 },
        })
        .pipe(
          map(({ items }) => {
            const [newest] = items;

            return newest?.undo.availability === 'possible' ? newest.id : null;
          }),
        ),
  });

  const history = createResource({
    params: () => ({ id: spoolId(), count: lineCount() }),
    load: ({ id, count }) => readHistory(id, count),
    keepPrevious: true,
  });

  function readHistory(id: string, count: number): Observable<HistoryAnswer> {
    const requests = Math.ceil(count / MOST_PER_REQUEST);

    const parts = Array.from({ length: requests }, (_, index) => {
      const offset = index * MOST_PER_REQUEST;

      return api.get('/api/v1/filament/spools/{spool_id}/history', {
        path: { spool_id: id },
        query: { limit: Math.min(MOST_PER_REQUEST, count - offset), offset },
      });
    });

    return forkJoin(parts).pipe(
      map((answers) => ({
        items: answers.flatMap((answer) => answer.items),
        total: answers[0].total,
      })),
    );
  }

  for (const resource of [page, description, history, emptyWeightUndo]) {
    keepFresh(resource, { everyMs: 30_000 });
  }

  return {
    page,
    description,
    history,
    emptyWeightUndo,

    showMore: () => lineCount.update((count) => count + LINES_PER_STEP),

    reload: () => {
      page.reload();
      description.reload();
      history.reload();
      emptyWeightUndo.reload();
    },
  };
}
