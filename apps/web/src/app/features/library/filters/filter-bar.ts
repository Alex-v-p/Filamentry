/**
 * The chips, the sort button, the filters in use with their count, and "Save this search", or on a
 * changed saved search "Save changes" and "Go back to saved". Above them, with "Filament needed"
 * on, how many match and for how many nobody knows.
 */
import { NgTemplateOutlet } from '@angular/common';
import { Component, ElementRef, computed, inject, viewChild } from '@angular/core';

import { Connection } from '../../../core/shell/connection';
import { Viewport } from '../../../core/shell/viewport';
import { Button } from '../../../shared/ui/button/button';
import { SubmitFeedback, SubmitSummary } from '../../../shared/ui/forms';
import { MovesFocusOn } from '../../../shared/ui/surface';
import { QuestionFilters } from '../../ai/library/question-filters';
import { LibraryAddress } from '../data/library-address';
import { LibraryStore } from '../data/library-store';
import { askFits } from '../fits/fit-results';
import { askGrams } from '../grams/gram-results';
import { SaveSearch } from '../saved/save-search';
import { SearchAnswer } from '../search/search-answer';
import { SearchHeading } from '../search/search-heading';
import { SortMenu } from '../sort/sort-menu';
import { appliedFilters } from './applied-filters';
import { FilterChips } from './filter-chips';
import { countWords, matchSentence } from './filter-count';
import { injectFilterNames } from './filter-names';
import { FiltersInUse } from './filters-in-use';

@Component({
  selector: 'app-filter-bar',
  imports: [
    Button,
    FilterChips,
    FiltersInUse,
    MovesFocusOn,
    NgTemplateOutlet,
    QuestionFilters,
    SearchHeading,
    SortMenu,
    SubmitSummary,
  ],
  templateUrl: './filter-bar.html',
  host: { class: 'mb-5 block' },
})
export class FilterBar {
  protected readonly address = inject(LibraryAddress);

  protected readonly viewport = inject(Viewport);

  protected readonly connection = inject(Connection);

  private readonly store = inject(LibraryStore);

  private readonly saveSearch = inject(SaveSearch);

  private readonly search = inject(SearchAnswer);

  private readonly grams = askGrams(this.address);

  private readonly fits = askFits(this.address);

  private readonly names = injectFilterNames(this.address);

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
  protected readonly hasSort = computed(() => !this.search.clearMatch());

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

  protected readonly noMatches = computed(() => this.search.outcome()?.layout === 'none');

  protected readonly canSave = computed(() => {
    const isSavedSearch = this.address.place().kind === 'search';

    return !isSavedSearch && (this.applied().length > 0 || this.hasWords());
  });

  private readonly saveButton = viewChild<ElementRef<HTMLButtonElement>>('saveButton');

  protected readonly saveFeedback = new SubmitFeedback({
    validate: () => this.searchSaveProblems(),
    submit: () => {
      const question = this.address.question();
      const button = this.saveButton()?.nativeElement;
      if (question && button) {
        this.saveSearch.save(question, button);
      }
    },
  });

  protected readonly changesFeedback = new SubmitFeedback({
    validate: () => this.searchSaveProblems(),
    submit: () => this.saveChanges(),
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

  private searchSaveProblems() {
    if (this.connection.isOffline() || this.store.isOffline()) {
      return [{ message: 'No connection. Reconnect to save this search.' }];
    }
    return this.address.question() ? [] : [{ message: 'Enter search words or choose a filter.' }];
  }

  protected restoreSaved(): void {
    void this.address.restoreSaved();
  }

  private saveChanges(): void {
    const search = this.address.savedSearch();
    const question = this.address.question();

    if (search && question) {
      this.saveSearch.saveChanges(search, question);
    }
  }
}
