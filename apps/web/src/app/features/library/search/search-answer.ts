/**
 * What the search of the open page answered, for the title block above the chips, the results
 * below them and the filter line. Provided by the library page.
 */
import { Injectable, computed, inject, linkedSignal } from '@angular/core';

import { ApiClient } from '../../../core/api/api-client';
import { createResource } from '../../../core/data/resource';
import { Viewport } from '../../../core/shell/viewport';
import { LibraryAddress } from '../data/library-address';
import { catalogueQuery } from '../data/library-query';
import { LibraryStore } from '../data/library-store';
import { correctionLine, matchedLine, resultsTitle } from './search-words';

/** The most that "Search for … anyway" lists. */
const EXACT_LIMIT = 200;

@Injectable()
export class SearchAnswer {
  private readonly address = inject(LibraryAddress);

  private readonly store = inject(LibraryStore);

  private readonly viewport = inject(Viewport);

  private readonly api = inject(ApiClient);

  /** Empty on a page without a search. */
  readonly text = computed(() => this.address.filters().q.trim());

  /** The words that are searched exactly as typed; another search ends it. */
  private readonly exactWords = linkedSignal<string, string | null>({
    source: () => this.text(),
    computation: () => null,
  });

  /*
   * ASSUMPTION(exact-address): D1 keeps "Search for … anyway" in the address as `exact=1`. The
   * library's address doesn't take that name yet, so the choice lasts until the page is left.
   */
  private readonly exact = createResource({
    params: () => {
      const question = this.address.question();

      return this.exactWords() && question ? catalogueQuery(question) : undefined;
    },
    load: (query) =>
      this.api.get('/api/v1/catalogue/models', {
        query: { ...query, exact: true, offset: 0, limit: EXACT_LIMIT },
      }),
  });

  readonly exactShown = computed(() => this.exactWords() !== null && !!this.exact.data());

  readonly models = computed(() =>
    this.exactShown() ? this.exact.data()!.items : this.store.models(),
  );

  readonly total = computed(() =>
    this.exactShown() ? this.exact.data()!.total : this.store.total(),
  );

  readonly outcome = computed(() =>
    this.exactShown() ? this.exact.data()!.search : this.store.search(),
  );

  readonly isSearching = computed(() => {
    const answered = this.store.answeredWords();

    // Without the server the words are searched on this device, at once.
    return !this.store.isOffline() && answered !== null && answered !== this.text();
  });

  /** The list failed while its rows still answer other words, as on a page opened anew. */
  readonly hasFailed = computed(() => this.isSearching() && this.store.list.refreshFailed());

  /** "Fits filament on hand" and "Filament needed" have parts of their own on the page. */
  private readonly hasOwnSections = computed(() => {
    const { fits, maxg } = this.address.filters();

    return !!fits || !!maxg;
  });

  /**
   * Null while unknown, and when nothing counts on a page with sections of its own: models can
   * still stand under "Can't tell", so "Nothing matches" could be untrue there.
   */
  readonly title = computed(() => {
    const total = this.total();

    if (!this.text() || this.isSearching() || total === null) {
      return null;
    }

    if (total === 0 && this.hasOwnSections()) {
      return null;
    }

    return resultsTitle(this.outcome(), total, this.text(), this.viewport.isPhone());
  });

  readonly matched = computed(() => {
    if (this.viewport.isPhone() || this.total() === 0) {
      return null;
    }

    return matchedLine(this.outcome()?.matched_fields ?? []);
  });

  readonly correction = computed(() => correctionLine(this.outcome()?.corrections ?? []));

  private readonly showsList = computed(
    () => this.address.view() === 'list' && !this.viewport.isPhone(),
  );

  /** The one model that is shown large, or null when the results are a grid or a list. */
  readonly clearMatch = computed(() => {
    const isLarge =
      !!this.text() &&
      !this.hasOwnSections() &&
      !this.showsList() &&
      this.outcome()?.layout === 'one';

    return isLarge ? (this.models()[0] ?? null) : null;
  });

  searchExactly(): void {
    this.exactWords.set(this.text());
  }
}
