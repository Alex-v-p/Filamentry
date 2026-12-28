/**
 * The address of the open library page: which list, which filters, which order. Reload, Back and a
 * bookmark give the same page. Provided by the library page, so that every part of the page reads
 * and changes the same one.
 */
import { Injectable, computed, effect, inject, untracked } from '@angular/core';
import { toSignal } from '@angular/core/rxjs-interop';
import { ActivatedRoute } from '@angular/router';

import { choiceFilter, textFilter, urlFilters } from '../../../core/data/url-filters';
import { PreferenceStore } from '../../../core/preferences/preference-store';
import {
  LIBRARY_FILTERS,
  NARROWING_NAMES,
  LibraryFilters,
  SORT_ORDERS,
  emptyFilters,
  isNarrowed,
} from './library-filters';
import { LibraryOrder, LibraryQuestion, filtersFromSaved } from './library-query';
import { LibraryStore } from './library-store';
import { LibraryPlace, MODELS_AT_ONCE, SavedSearch, SortOrder } from './library-types';

export type LibraryView = 'grid' | 'list';

const isView = (stored: unknown): stored is LibraryView => stored === 'grid' || stored === 'list';

const isOrder = (stored: unknown): stored is SortOrder => SORT_ORDERS.includes(stored as SortOrder);

/**
 * A saved search whose tag or collection was deleted runs without it (board G52.9), so it isn't a
 * filter of the page either.
 */
function withoutLost(filters: LibraryFilters, saved: SavedSearch): LibraryFilters {
  if (saved.lost_filters.length === 0) {
    return filters;
  }

  const lost = new Set(saved.lost_filters.map((one) => one.id));

  return {
    ...filters,
    tag: filters.tag.filter((id) => !lost.has(id)),
    collection: filters.collection.filter((id) => !lost.has(id)),
  };
}

@Injectable()
export class LibraryAddress {
  private readonly route = inject(ActivatedRoute);

  private readonly store = inject(LibraryStore);

  /** A step that changes the sort is on its way. */
  private isSorting = false;

  private readonly url = urlFilters({
    ...LIBRARY_FILTERS,
    question: { ...textFilter(), isOrder: true },
    // The order an entry showed without the owner having chosen one for it. A sort changes what
    // the browser remembers, so the entry it leaves names its order here for Back. Unlike `sort`
    // it gives way to search words, and the next step drops it.
    was: {
      ...choiceFilter<SortOrder | ''>(['', ...SORT_ORDERS], ''),
      isOrder: true,
      writeInFull: (was: SortOrder | '') => this.heldOrder(was),
    },
  });

  private readonly params = toSignal(this.route.paramMap, {
    initialValue: this.route.snapshot.paramMap,
  });

  private readonly data = toSignal(this.route.data, { initialValue: this.route.snapshot.data });

  private readonly rememberedView = inject(PreferenceStore).preference<LibraryView>(
    'library.view',
    'grid',
    isView,
  );

  private readonly rememberedSort = inject(PreferenceStore).preference<SortOrder>(
    'library.sort',
    'recent',
    isOrder,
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

    return this.store.searches()?.find((search) => search.id === place.id) ?? null;
  });

  /** A saved search whose filters were changed on this page. */
  readonly isChanged = computed(() => this.place().kind === 'search' && this.url.values().changed);

  /** The filters in force: those of the address, or those of the unchanged saved search. */
  readonly filters = computed<LibraryFilters>(() => {
    const address = this.url.values();
    const saved = this.savedSearch();

    if (!saved) {
      return address;
    }

    if (address.changed) {
      return withoutLost(address, saved);
    }

    const { view, shown } = address;

    return withoutLost({ ...address, ...filtersFromSaved(saved.filters), view, shown }, saved);
  });

  /** A filter is on, apart from the search words and the list itself. */
  readonly isNarrowed = computed(() => isNarrowed(this.filters()));

  readonly questionRunId = computed(() => this.url.values().question);

  /** The filter names of the address in the order they were added. */
  readonly namesInAddress = this.url.namesInAddress;

  /** Best match with search words, else the order used last. */
  readonly order = computed<LibraryOrder>(() => {
    const text = this.orderText();

    return { order: text.replace(/^-/, '') as SortOrder, reversed: text.startsWith('-') };
  });

  readonly view = computed<LibraryView>(
    () => this.url.values().view || this.rememberedView.value(),
  );

  /** How many models the page shows. */
  readonly shown = computed(() => this.url.values().shown);

  /** The order in force as the address writes it. */
  private orderText(): string {
    const { q, sort } = this.filters();
    const hasWords = !!q.trim();

    // "Best match" says nothing without words.
    if (sort && (hasWords || !sort.endsWith('relevance'))) {
      return sort;
    }

    return hasWords ? 'relevance' : this.url.values().was || this.rememberedSort.value();
  }

  /** What the entry that is being left writes as `was`. */
  private heldOrder(was: SortOrder | ''): string[] {
    const { q, sort } = this.filters();

    if (!this.isSorting || sort || q.trim()) {
      return was ? [was] : [];
    }

    return [this.rememberedSort.value()];
  }

  /** What to ask for. Null while the saved search of the page isn't known yet. */
  readonly question = computed<LibraryQuestion | null>(() => {
    if (this.place().kind === 'search' && !this.savedSearch()) {
      return null;
    }

    return { place: this.place(), filters: this.filters(), order: this.order() };
  });

  constructor() {
    void this.url.tidy();
    this.store.open();

    effect(() => this.takeLostFromAddress());

    effect(() => {
      const question = this.question();
      const place = this.place();
      const shown = this.shown();

      untracked(() => {
        if (question) {
          this.store.show(question, shown);
        } else {
          this.store.awaitSavedSearch(place, shown);
        }
      });
    });
  }

  /**
   * One step in the history, so all picks of one popover or panel go in one call. On a saved
   * search the address then holds all its filters, with `changed=1`.
   */
  set(changes: Partial<LibraryFilters>): Promise<boolean> {
    const saved = this.savedSearch();
    const dropped = {
      ...(this.endsHeldOrder(changes) ? { was: '' as const } : {}),
      ...(changes.q !== undefined || NARROWING_NAMES.some((name) => name in changes)
        ? { question: '' }
        : {}),
    };

    if (!saved) {
      return this.url.set({ ...changes, ...dropped });
    }

    const base = this.url.values().changed ? {} : filtersFromSaved(saved.filters);

    // A deleted tag or collection never goes into the address: once the search is saved without
    // it, the address would be the only thing that still names it, and it would filter again.
    const { tag, collection } = this.filters();
    const kept = saved.lost_filters.length > 0 ? { tag, collection } : {};

    return this.url.set({ ...base, ...kept, ...changes, ...dropped, changed: true });
  }

  /** An address that already names a deleted tag or collection, such as a bookmarked one. */
  private takeLostFromAddress(): void {
    const saved = this.savedSearch();
    const address = this.url.values();

    if (!saved || !address.changed) {
      return;
    }

    const { tag, collection } = withoutLost(address, saved);

    if (tag.length < address.tag.length || collection.length < address.collection.length) {
      untracked(() => void this.url.replace({ tag, collection }));
    }
  }

  /** `was` stays while only filters change: an order is chosen or other words are searched. */
  private endsHeldOrder({ sort, q }: Partial<LibraryFilters>): boolean {
    return sort !== undefined || (q !== undefined && q !== this.filters().q);
  }

  /** "Clear all": the filters, never the search words, the order or the list. */
  clearFilters(): Promise<boolean> {
    return this.set(emptyFilters());
  }

  /** "Go back to saved". */
  restoreSaved(): Promise<boolean> {
    return this.url.set({ ...emptyFilters(), q: '', sort: '', changed: false, was: '' });
  }

  async sortBy(order: SortOrder, reversed = false): Promise<boolean> {
    const isBestMatch = order === 'relevance' && !reversed && !!this.filters().q.trim();
    const isSavedSearch = this.place().kind === 'search';

    this.isSorting = true;

    const done = await this.set({
      sort: isBestMatch ? '' : `${reversed ? '-' : ''}${order}`,
    }).finally(() => (this.isSorting = false));

    // Remembered after the step, which still has to write the order it leaves. "Best match"
    // belongs to the words of one search, and a saved search keeps its sort to itself.
    if (done !== false && order !== 'relevance' && !isSavedSearch) {
      this.rememberedSort.set(order);
    }

    return done;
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
