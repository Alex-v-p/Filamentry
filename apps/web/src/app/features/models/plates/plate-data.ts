/** The plates of one revision with their figures, and the files of the model to name them. */
import { inject } from '@angular/core';
import { forkJoin, map } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import type { components } from '../../../core/api/generated/api';
import { Resource, createResource } from '../../../core/data/resource';
import { ModelStore } from '../data/model-store';
import type { FileRow } from '../files/file-actions';

export type PlateFiguresData = components['schemas']['PlateFiguresOut'];

export interface RevisionPlateData {
  plates: PlateFiguresData[];
  total: components['schemas']['FiguresTotal'];
  files: FileRow[];
}

/**
 * Reads again whenever the page reads itself again, so what was saved elsewhere shows here too.
 * Call in an injection context.
 */
export function revisionPlates(
  modelId: () => string,
  revisionId: () => string | null,
): Resource<RevisionPlateData> {
  const api = inject(ApiClient);
  const store = inject(ModelStore, { optional: true });

  return createResource({
    params: () => {
      const revision = revisionId();

      return revision
        ? { modelId: modelId(), revision, at: store?.page.updatedAt() ?? 0 }
        : undefined;
    },
    load: ({ modelId: model, revision }) =>
      forkJoin({
        plates: api.get('/api/v1/imports/revisions/{revision_id}/plates', {
          path: { revision_id: revision },
        }),
        files: api.get('/api/v1/catalogue/models/{model_id}/files', {
          path: { model_id: model },
        }),
      }).pipe(
        map(({ plates, files }) => ({
          plates: plates.plates,
          total: plates.total,
          files: files.files,
        })),
      ),
    keepPrevious: true,
  });
}
