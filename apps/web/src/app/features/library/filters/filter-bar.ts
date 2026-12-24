/**
 * The chips, the sort button, the filters in use with their count, and "Save this search", or on a
 * changed saved search "Save changes" and "Go back to saved". Above them, with "Filament needed"
 * on, how many match and for how many nobody knows.
 */
import { NgTemplateOutlet } from '@angular/common';
import { Component, computed, effect, inject, untracked } from '@angular/core';

import { ApiClient } from '../../../core/api/api-client';
import { createResource } from '../../../core/data/resource';
import { Connection } from '../../../core/shell/connection';
import { Viewport } from '../../../core/shell/viewport';
import { Button } from '../../../shared/ui/button/button';
import { DeviceCopy } from '../data/device-copy';
import { LibraryAddress } from '../data/library-address';
import { LibraryStore } from '../data/library-store';
import { askFits } from '../fits/fit-results';
import { askGrams } from '../grams/gram-results';
import { SaveSearch } from '../saved/save-search';
import { SearchAnswer } from '../search/search-answer';
import { SearchHeading } from '../search/search-heading';
import { SortMenu } from '../sort/sort-menu';
import { LibraryChanges } from '../tags/library-changes';
import { appliedFilters } from './applied-filters';
import type { FilterNames } from './filter-catalogue';
import { FilterChips } from './filter-chips';
import { countWords, matchSentence } from './filter-count';
import { FiltersInUse } from './filters-in-use';

@Component({
  selector: 'app-filter-bar',
  imports: [Button, FilterChips, FiltersInUse, NgTemplateOutlet, SearchHeading, SortMenu],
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

  private readonly search = inject(SearchAnswer);

  private readonly deviceCopy = inject(DeviceCopy);

  private readonly changes = inject(LibraryChanges);

  private readonly grams = askGrams(this.address);

  private readonly fits = askFits(this.address);

  /** Only read when a tag is in use: the address holds its id. */
  private readonly tags = createResource({
    params: () => (this.address.filters().tag.length > 0 ? 'tags' : undefined),
    load: () => this.api.get('/api/v1/library/tags'),
  });

  private readonly names = computed<FilterNames>(() => ({
    tag: {
      // Without the server the names are those kept with the models.
      ...this.deviceCopy.library()?.tags,
      ...Object.fromEntries((this.tags.data()?.tags ?? []).map((tag) => [tag.id, tag.name])),
    },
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

  protected readonly showsPhoneHeading = computed(() => this.viewport.isPhone() && this.hasWords());

  protected readonly isRecent = computed(() => this.address.place().kind === 'recent');

  /** A clear match stands alone, so it has nothing to sort (D1, "Which layout"). */
  protected readonly hasSort = computed(() => this.viewport.isPhone() || !this.search.clearMatch());

  /**
   * Null while unknown, and when the title of a search says it already. With "Fits filament on
   * hand" the sections say how many fit.
   */
  protected readonly count = computed(() => {
    const { fits, maxg } = this.address.filters();

    if (this.search.title() && !fits && !maxg) {
      return null;
    }

    if (fits && this.store.isOffline() && this.isNoneFittingYet()) {
      return null;
    }

    const isAsked = fits && !this.store.isOffline();
    const fitting = isAsked ? this.fits.data()?.fits.length : undefined;
    const total = fitting ?? this.store.total();

    return total === null ? null : countWords(total, this.address.filters());
  });

  /** "0 models fit" would claim too much while some models were never checked. */
  private isNoneFittingYet(): boolean {
    const kept = this.store.offlineView()?.fits;

    return !!kept && kept.fits.length === 0 && kept.cannot_judge.some((row) => row.isUnchecked);
  }

  protected readonly matches = computed(() => {
    const kept = this.store.isOffline() ? this.store.offlineView()?.grams : this.grams.data();
    const { fits, maxg } = this.address.filters();
    // With "Fits filament on hand" the sections have their own, larger, number of unknowns.
    const answer = maxg && !fits ? kept : undefined;

    if (!answer) {
      return null;
    }

    const unknown = answer.no_estimate.length + answer.material_unknown.length;

    return matchSentence(answer.matches.length, unknown);
  });

  protected readonly canSave = computed(() => {
    const isSavedSearch = this.address.place().kind === 'search';

    return (
      !isSavedSearch &&
      !this.connection.isOffline() &&
      (this.applied().length > 0 || this.hasWords())
    );
  });

  /** A saved search whose words, filters or sort differ from what was saved (board G52.8). */
  protected readonly isChangedSearch = computed(
    () => this.address.isChanged() && !!this.address.savedSearch(),
  );

  protected readonly hasSecondLine = computed(
    () => this.applied().length > 0 || this.canSave() || this.isChangedSearch(),
  );

  protected readonly isSavingChanges = computed(() => {
    const search = this.address.savedSearch();

    return !!search && this.saveSearch.isSaving(search.id);
  });

  /** The number stands on a line of its own in the narrow forms, unless the title says it. */
  protected readonly showsPlainCount = computed(
    () => this.hasSecondLine() || this.address.place().kind === 'all',
  );

  constructor() {
    // A deleted tag that Undo brought back has a name again.
    effect(() => {
      if (this.changes.revision() > 0) {
        untracked(() => this.tags.reload());
      }
    });
  }

  protected save(event: Event): void {
    const question = this.address.question();

    if (question) {
      this.saveSearch.save(question, event.currentTarget as HTMLElement);
    }
  }

  protected saveChanges(): void {
    const search = this.address.savedSearch();
    const question = this.address.question();

    if (search && question) {
      this.saveSearch.saveChanges(search, question);
    }
  }
}
