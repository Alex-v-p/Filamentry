/**
 * The chips, the sort button, the filters in use with their count, and "Save this search". Above
 * them, with "Filament needed" on, how many match and for how many nobody knows.
 */
import { Component, computed, inject } from '@angular/core';

import { ApiClient } from '../../../core/api/api-client';
import { createResource } from '../../../core/data/resource';
import { Connection } from '../../../core/shell/connection';
import { Viewport } from '../../../core/shell/viewport';
import { LibraryAddress } from '../data/library-address';
import { LibraryStore } from '../data/library-store';
import { askFits } from '../fits/fit-results';
import { askGrams } from '../grams/gram-results';
import { SaveSearch } from '../saved/save-search';
import { SortMenu } from '../sort/sort-menu';
import { appliedFilters } from './applied-filters';
import type { FilterNames } from './filter-catalogue';
import { FilterChips } from './filter-chips';
import { countWords, matchSentence } from './filter-count';
import { FiltersInUse } from './filters-in-use';

@Component({
  selector: 'app-filter-bar',
  imports: [FilterChips, FiltersInUse, SortMenu],
  templateUrl: './filter-bar.html',
  host: { class: 'mb-5 block' },
})
export class FilterBar {
  protected readonly address = inject(LibraryAddress);

  protected readonly viewport = inject(Viewport);

  protected readonly connection = inject(Connection);

  private readonly store = inject(LibraryStore);

  private readonly api = inject(ApiClient);

  private readonly saveSearch = inject(SaveSearch);

  private readonly grams = askGrams(this.address);

  private readonly fits = askFits(this.address);

  /** Only read when a tag is in use: the address holds its id. */
  private readonly tags = createResource({
    params: () => (this.address.filters().tag.length > 0 ? 'tags' : undefined),
    load: () => this.api.get('/api/v1/library/tags'),
  });

  private readonly names = computed<FilterNames>(() => ({
    tag: Object.fromEntries((this.tags.data()?.tags ?? []).map((tag) => [tag.id, tag.name])),
    collection: Object.fromEntries(
      (this.store.contents()?.collections ?? []).map((one) => [one.id, one.name]),
    ),
  }));

  protected readonly applied = computed(() =>
    appliedFilters(
      this.address.filters(),
      this.names(),
      this.address.namesInAddress(),
      this.address.place().kind,
    ),
  );

  private readonly hasWords = computed(() => !!this.address.filters().q.trim());

  protected readonly isRecent = computed(() => this.address.place().kind === 'recent');

  /** Null while unknown. With "Fits filament on hand" the sections say how many fit. */
  protected readonly count = computed(() => {
    const isAsked = this.address.filters().fits && !this.store.isOffline();
    const fitting = isAsked ? this.fits.data()?.fits.length : undefined;
    const total = fitting ?? this.store.total();

    return total === null ? null : countWords(total, this.address.filters());
  });

  protected readonly matches = computed(() => {
    const kept = this.store.isOffline() ? this.store.offlineView()?.grams : this.grams.data();
    const answer = this.address.filters().maxg ? kept : undefined;

    if (!answer) {
      return null;
    }

    const unknown = answer.no_estimate.length + answer.material_unknown.length;

    return matchSentence(answer.matches.length, unknown);
  });

  protected readonly canSave = computed(() => {
    const isUnchanged = this.address.place().kind === 'search' && !this.address.isChanged();

    return (
      !isUnchanged && !this.connection.isOffline() && (this.applied().length > 0 || this.hasWords())
    );
  });

  protected readonly hasSecondLine = computed(() => this.applied().length > 0 || this.canSave());

  /** The number stands on a line of its own in the narrow forms, unless the title says it. */
  protected readonly showsPlainCount = computed(
    () => this.hasSecondLine() || this.address.place().kind === 'all',
  );

  protected save(event: Event): void {
    const question = this.address.question();

    if (question) {
      this.saveSearch.save(question, event.currentTarget as HTMLElement);
    }
  }
}
