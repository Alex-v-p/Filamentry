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

  const query = computed(() => catalogueQuery(question()), {
    equal: (first, second) => JSON.stringify(first) === JSON.stringify(second),
  });

  /** The picks as they were 250 ms ago: nothing is counted while the owner is still typing. */
  const settled = signal(untracked(question));

  effect((onCleanup) => {
    query();

    const timer = setTimeout(() => settled.set(untracked(question)), COUNT_AFTER_MS);

    onCleanup(() => clearTimeout(timer));
  });

  const asked = computed(() => catalogueQuery(settled()), {
    equal: (first, second) => JSON.stringify(first) === JSON.stringify(second),
  });

  const onDevice = computed(() => {
    const copy = store.isOffline() ? deviceCopy.library() : null;

    return copy ? deviceChoices(copy, settled()) : null;
  });

  const isWaiting = computed(() => JSON.stringify(asked()) !== JSON.stringify(query()));

  const resource = createResource<CatalogueQuery, CatalogueChoices>({
    params: asked,
    load: (params) => api.get('/api/v1/catalogue/choices', { query: params }),
    keepPrevious: true,
  });

  const isLate = computed(() => resource.busy() || resource.outdated() || isWaiting());

  return {
    answer: computed(() => (store.isOffline() ? onDevice()?.choices : resource.data())),
    current: computed(() => {
      if (store.isOffline()) {
        const device = onDevice();

        return device?.isCounted && !isWaiting() ? device.choices : null;
      }

      return isLate() || resource.problem() ? null : (resource.data() ?? null);
    }),
    failed: computed(() =>
      store.isOffline() ? !onDevice()?.isCounted : !!resource.problem() && !isLate(),
    ),
  };
}
