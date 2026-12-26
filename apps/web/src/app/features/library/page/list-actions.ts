/**
 * What can be done with the open collection or saved search itself: its "…" menu and, for a filled
 * collection, "Add models". They stand beside the title and, on a phone, in the top bar (boards
 * G36, G50 and G56).
 */
import { Injectable, computed, inject } from '@angular/core';

import type { PageAction, PageOverride } from '../../../core/shell/page-info';
import { CollectionDialogs } from '../collections/collection-dialogs';
import { LibraryAddress } from '../data/library-address';
import { LibraryStore } from '../data/library-store';
import { SaveSearch } from '../saved/save-search';

/** Where the phone's back arrow leads from a list that was opened directly (board G58). */
const COLLECTIONS_PAGE = '/collections';

@Injectable()
export class ListActions {
  private readonly address = inject(LibraryAddress);

  private readonly store = inject(LibraryStore);

  private readonly collections = inject(CollectionDialogs);

  private readonly savedSearches = inject(SaveSearch);

  /** Null on other lists, and until the collection is known. */
  readonly collection = computed(() => {
    const place = this.address.place();

    if (place.kind !== 'collection') {
      return null;
    }

    return this.store.contents()?.collections.find((one) => one.id === place.id) ?? null;
  });

  /** What the "…" is about; null on a list without one. */
  readonly menuName = computed(
    () => this.collection()?.name ?? this.address.savedSearch()?.name ?? null,
  );

  /** An empty collection has the button in its own block (board G51.10). */
  readonly canAddModels = computed(() => !!this.collection()?.models);

  openMenu(origin: HTMLElement): void {
    const collection = this.collection();
    const search = this.address.savedSearch();

    if (collection) {
      this.collections.openMenu(collection, origin);
    } else if (search) {
      this.savedSearches.openMenu(search.id, origin);
    }
  }

  addModels(origin: HTMLElement): void {
    const collection = this.collection();

    if (collection) {
      this.collections.addModels(collection, origin);
    }
  }

  /** Both lists are pages inside on a phone: a back arrow and their actions. */
  readonly phoneBar = computed<PageOverride>(() => {
    const { kind } = this.address.place();

    if (kind !== 'collection' && kind !== 'search') {
      return {};
    }

    const actions: PageAction[] = [];
    const name = this.menuName();

    if (this.canAddModels()) {
      actions.push({
        icon: 'plus',
        label: 'Add models',
        needsConnection: true,
        run: (origin) => this.addModels(origin),
      });
    }

    if (name !== null) {
      actions.push({
        icon: 'more',
        label: `More for ${name}`,
        run: (origin) => this.openMenu(origin),
      });
    }

    return { kind: 'inside', up: COLLECTIONS_PAGE, alsoUp: 'any', actions };
  });
}
