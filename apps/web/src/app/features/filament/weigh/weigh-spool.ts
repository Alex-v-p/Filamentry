/** What the panel shows of the chosen spool besides the preview. */
import { computed, inject } from '@angular/core';
import { forkJoin } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import { createResource } from '../../../core/data/resource';
import { exactGrams } from '../text/amount-text';
import type { SpoolView } from './weigh-types';

/** Call in an injection context. */
export function createSpoolFacts(spoolId: () => string | null) {
  const api = inject(ApiClient);

  return createResource({
    params: () => spoolId() ?? undefined,
    load: (id) =>
      forkJoin({
        spool: api.get('/api/v1/spools/{spool_id}', { path: { spool_id: id } }),
        page: api.get('/api/v1/filament/spools/{spool_id}', { path: { spool_id: id } }),
      }),
  });
}

export type SpoolFacts = ReturnType<typeof createSpoolFacts>;

/** The empty weight that is saved with the spool; null when none is. */
export function savedTareOf(spool: SpoolView | undefined) {
  if (!spool?.saved_tare_g) {
    return null;
  }

  const copied = spool.tare_copied_from;
  const guess = copied ? `A guess, copied from ${copied}` : 'A guess';

  return {
    grams: `${spool.tare_is_guess ? '≈' : ''}${exactGrams(spool.saved_tare_g)}`,
    source: spool.tare_is_guess ? guess : 'Saved with this spool',
    button: spool.tare_is_guess ? 'Confirm or change' : 'Change',
  };
}
