/**
 * The address of the open library page: which list, which filters, which order. Reload, Back and a
 * bookmark give the same page. Provided by the library page, so that every part of the page reads
 * and changes the same one.
 */
import { Injectable, computed, effect, inject, untracked } from '@angular/core';
import { toSignal } from '@angular/core/rxjs-interop';
import { ActivatedRoute } from '@angular/router';

import { urlFilters } from '../../../core/data/url-filters';
import { PreferenceStore } from '../../../core/preferences/preference-store';
import {
  LIBRARY_FILTERS,
  LibraryFilters,
  SORT_ORDERS,
  emptyFilters,
  isNarrowed,
} from './library-filters';
import { LibraryOrder, LibraryQuestion, filtersFromSaved } from './library-query';
import { LibraryStore } from './library-store';
import { LibraryPlace, MODELS_AT_ONCE, SortOrder } from './library-types';

export type LibraryView = 'grid' | 'list';

const isView = (stored: unknown): stored is LibraryView => stored === 'grid' || stored === 'list';

const isOrderText = (stored: unknown): stored is string =>
  typeof stored === 'string' && SORT_ORDERS.includes(stored.replace(/^-/, '') as SortOrder);

@Injectable()
export class LibraryAddress {
  private readonly route = inject(ActivatedRoute);

  private readonly store = inject(LibraryStore);

  private readonly url = urlFilters(LIBRARY_FILTERS);

  private readonly params = toSignal(this.route.paramMap, {
    initialValue: this.route.snapshot.paramMap,
  });

  private readonly data = toSignal(this.route.data, { initialValue: this.route.snapshot.data });

  private readonly rememberedView = inject(PreferenceStore).preference<LibraryView>(
    'library.view',
    'grid',
    isView,
  );

  private readonly rememberedSort = inject(PreferenceStore).preference<string>(
    'library.sort',
    'recent',
    isOrderText,
  );

  readonly place = computed<LibraryPlace>(() => {
    const kind = (this.data()['place'] ?? 'all') as LibraryPlace['kind'];
    const id = this.params().get('id') ?? '';

    return kind === 'collection' || kind === 'search' ? { kind, id } : { kind };
  });

  /** The saved search of this page, or null while it loads and on other lists. */
  readonly savedSearch = computed(() => {
    const place = this.place();

    if (place.kind !== 'search') {
      return null;
    }

    return this.store.savedSearches.data()?.find((search) => search.id === place.id) ?? null;
  });

  /** A saved search whose filters were changed on this page. */
  readonly isChanged = computed(() => this.place().kind === 'search' && this.url.values().changed);

  /** The filters in force: those of the address, or those of the unchanged saved search. */
  readonly filters = computed<LibraryFilters>(() => {
    const address = this.url.values();
    const saved = this.savedSearch();

    if (!saved || address.changed) {
      return address;
    }

    const { view, shown } = address;

    return { ...address, ...filtersFromSaved(saved.filters), view, shown };
  });

  /** A filter is on, apart from the search words and the list itself. */
  readonly isNarrowed = computed(() => isNarrowed(this.filters()));

  /** The filter names of the address in the order they were added. */
  readonly namesInAddress = this.url.namesInAddress;

  /** Best match with search words, else the order used last. */
  readonly order = computed<LibraryOrder>(() => {
    const words = this.filters().q.trim();
    const chosen = this.filters().sort;
    const remembered = words ? 'relevance' : this.rememberedSort.value();
    const text = chosen || remembered;

    return { order: text.replace(/^-/, '') as SortOrder, reversed: text.startsWith('-') };
  });

  readonly view = computed<LibraryView>(
    () => this.url.values().view || this.rememberedView.value(),
  );

  /** How many models the page shows. */
  readonly shown = computed(() => this.url.values().shown);

  /** What to ask for. Null while the saved search of the page isn't known yet. */
  readonly question = computed<LibraryQuestion | null>(() => {
    if (this.place().kind === 'search' && !this.savedSearch()) {
      return null;
    }

    return { place: this.place(), filters: this.filters(), order: this.order() };
  });

  constructor() {
    void this.url.tidy();

    effect(() => {
      const question = this.question();
      const shown = this.shown();

      if (question) {
        untracked(() => this.store.show(question, shown));
      }
    });
  }

  /**
   * One step in the history, so all picks of one popover or panel go in one call. On a saved
   * search the address then holds all its filters, with `changed=1`.
   */
  set(changes: Partial<LibraryFilters>): Promise<boolean> {
    const saved = this.savedSearch();

    if (!saved) {
      return this.url.set(changes);
    }

    const base = this.url.values().changed ? {} : filtersFromSaved(saved.filters);

    return this.url.set({ ...base, ...changes, changed: true });
  }

  /** "Clear all": the filters, never the search words, the order or the list. */
  clearFilters(): Promise<boolean> {
    return this.set(emptyFilters());
  }

  /** "Go back to saved". */
  restoreSaved(): Promise<boolean> {
    return this.url.set({ ...emptyFilters(), q: '', sort: '', changed: false });
  }

  sortBy(order: SortOrder, reversed = false): Promise<boolean> {
    const text = `${reversed ? '-' : ''}${order}`;

    // "Best match" belongs to the words of this search; it isn't an order to remember.
    if (order !== 'relevance') {
      this.rememberedSort.set(text);
    }

    return this.set({ sort: text === 'recent' ? '' : text });
  }

  setView(view: LibraryView): Promise<boolean> {
    this.rememberedView.set(view);

    return this.url.replace({ view: view === 'grid' ? '' : view });
  }

  showMore(): Promise<boolean> {
    return this.url.replace({ shown: this.shown() + MODELS_AT_ONCE });
  }

  rowsLoaded(): void {
    this.url.rowsLoaded();
  }

  undoStep(): (() => void) | null {
    return this.url.undoStep();
  }
}
