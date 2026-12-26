/** The names of what the address holds by id: tags and collections. */
import { Signal, computed, effect, inject, untracked } from '@angular/core';

import { ApiClient } from '../../../core/api/api-client';
import { createResource } from '../../../core/data/resource';
import { DeviceCopy } from '../data/device-copy';
import type { LibraryAddress } from '../data/library-address';
import { LibraryStore } from '../data/library-store';
import { LibraryChanges } from '../tags/library-changes';
import type { FilterNames } from './filter-catalogue';

/** Call in an injection context. */
export function injectFilterNames(address: LibraryAddress): Signal<FilterNames> {
  const api = inject(ApiClient);

  const store = inject(LibraryStore);

  const deviceCopy = inject(DeviceCopy);

  const changes = inject(LibraryChanges);

  /** Only read when a tag is in use. */
  const tags = createResource({
    params: () => (address.filters().tag.length > 0 ? 'tags' : undefined),
    load: () => api.get('/api/v1/library/tags'),
  });

  // A deleted tag that Undo brought back has a name again.
  effect(() => {
    if (changes.revision() > 0) {
      untracked(() => tags.reload());
    }
  });

  return computed(() => ({
    tag: {
      // Without the server the names are those kept with the models.
      ...deviceCopy.library()?.tags,
      ...Object.fromEntries((tags.data()?.tags ?? []).map((tag) => [tag.id, tag.name])),
    },
    collection: Object.fromEntries(
      (store.contents()?.collections ?? []).map((one) => [one.id, one.name]),
    ),
  }));
}
