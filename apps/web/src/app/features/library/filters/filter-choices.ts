/**
 * The numbers behind the choices, asked 250 ms after a pick. Late or failed numbers never block a
 * choice: the list of choices stays, only its numbers are missing. Without a connection the choices
 * and their numbers come from the models on this device.
 */
import { Signal, computed, effect, inject, signal, untracked } from '@angular/core';

import { ApiClient } from '../../../core/api/api-client';
import { createResource } from '../../../core/data/resource';
import { DeviceCopy } from '../data/device-copy';
import type { LibraryAddress } from '../data/library-address';
import type { LibraryFilters } from '../data/library-filters';
import { CatalogueQuery, catalogueQuery } from '../data/library-query';
import { LibraryStore } from '../data/library-store';
import { deviceChoices } from './device-choices';
import type { CatalogueChoices } from './filter-catalogue';

export const COUNT_AFTER_MS = 250;

export interface FilterCounts {
  /** The latest answer, for which choices there are. Its numbers may be of earlier picks. */
  answer: Signal<CatalogueChoices | undefined>;

  /** The answer for the picks as they are now, or null while it is on its way or failed. */
  current: Signal<CatalogueChoices | null>;

  failed: Signal<boolean>;
}

/** Call in an injection context. */
export function createFilterCounts(
  address: LibraryAddress,
  draft: () => LibraryFilters,
): FilterCounts {
  const api = inject(ApiClient);

  const store = inject(LibraryStore);

  const deviceCopy = inject(DeviceCopy);

  const question = computed(() => ({
    place: address.place(),
    filters: draft(),
    order: address.order(),
  }));

  const onDevice = computed(() => {
    const copy = store.isOffline() ? deviceCopy.library() : null;

    return copy ? deviceChoices(copy, question()) : null;
  });

  const query = computed(() => catalogueQuery(question()), {
    equal: (first, second) => JSON.stringify(first) === JSON.stringify(second),
  });

  const asked = signal<CatalogueQuery>(untracked(query));

  effect((onCleanup) => {
    const next = query();
    const timer = setTimeout(() => asked.set(next), COUNT_AFTER_MS);

    onCleanup(() => clearTimeout(timer));
  });

  const resource = createResource<CatalogueQuery, CatalogueChoices>({
    params: asked,
    load: (params) => api.get('/api/v1/catalogue/choices', { query: params }),
    keepPrevious: true,
  });

  const isLate = computed(
    () =>
      resource.busy() || resource.outdated() || JSON.stringify(asked()) !== JSON.stringify(query()),
  );

  return {
    answer: computed(() => (store.isOffline() ? onDevice()?.choices : resource.data())),
    current: computed(() => {
      if (store.isOffline()) {
        const device = onDevice();

        return device?.isCounted ? device.choices : null;
      }

      return isLate() || resource.problem() ? null : (resource.data() ?? null);
    }),
    failed: computed(() =>
      store.isOffline() ? !onDevice()?.isCounted : !!resource.problem() && !isLate(),
    ),
  };
}
