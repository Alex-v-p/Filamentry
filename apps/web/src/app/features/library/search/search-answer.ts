/**
 * What the search of the open page answered, for the title block above the chips, the results
 * below them and the filter line. Provided by the library page.
 */
import { Injectable, computed, inject, linkedSignal } from '@angular/core';

import { ApiClient } from '../../../core/api/api-client';
import { createResource } from '../../../core/data/resource';
import { Viewport } from '../../../core/shell/viewport';
import { injectMeaningSearch } from '../../ai/library/meaning-search';
import { LibraryAddress } from '../data/library-address';
import { catalogueQuery } from '../data/library-query';
import { LibraryStore } from '../data/library-store';
import { askedNow } from '../filters/shown-answers';
import { FitResults } from '../fits/fit-results';
import { GramResults } from '../grams/gram-results';
import { correctionLine, matchedLine, resultsTitle } from './search-words';

/** The most that "Search for … anyway" lists. */
const EXACT_LIMIT = 200;

/** Models, not rows: a model that stands in two answers counts once. */
function countModels(...sections: (readonly { model: { id: string } }[] | undefined)[]): number {
  return new Set(sections.flatMap((rows) => rows?.map((row) => row.model.id) ?? [])).size;
}

@Injectable()
export class SearchAnswer {
  private readonly address = inject(LibraryAddress);

  private readonly store = inject(LibraryStore);

  private readonly viewport = inject(Viewport);

  private readonly api = inject(ApiClient);

  private readonly fits = inject(FitResults).answer;

  private readonly grams = inject(GramResults).answer;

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

  /** "Fits filament on hand" and "Filament needed" have parts of their own on the page. */
  readonly hasOwnSections = computed(() => {
    const { fits, maxg } = this.address.filters();

    return !!fits || !!maxg;
  });

  readonly meaning = injectMeaningSearch(this.text);

  private readonly answeredTotal = computed(() => {
    if (this.hasOwnSections()) {
      return this.store.isOffline() ? this.totalInKeptSections() : this.totalInSections();
    }

    return this.exactShown() ? this.exact.data()!.total : this.store.total();
  });

  private readonly isSectionAnswerComing = computed(() => {
    const { fits, maxg } = this.address.filters();
    const needed = [...(fits ? [this.fits] : []), ...(maxg ? [this.grams] : [])];

    // A failed answer isn't coming, so an old number would stand for a list that isn't shown.
    return !this.store.isOffline() && needed.every((answer) => !answer.problem());
  });

  /**
   * How many models match the words, in whichever section they stand. Null while unknown, also
   * while the list still answers other words. Another filter or sort order keeps the number that is
   * shown until its answer is there, so the title doesn't vanish; other words or another list
   * start from nothing.
   */
  readonly total = linkedSignal<
    { listed: string; answered: number | null; isComing: boolean },
    number | null
  >({
    source: () => ({
      listed: JSON.stringify([this.text(), this.address.place()]),
      // The list's number belongs to the words before until it has answered these.
      answered: this.isSearching() ? null : this.answeredTotal(),
      isComing: this.isSectionAnswerComing(),
    }),
    computation: ({ listed, answered, isComing }, previous) => {
      const isSameList = previous?.source.listed === listed;

      return answered === null && isComing && isSameList ? previous.value : answered;
    },
  });

  readonly outcome = computed(() =>
    this.exactShown() ? this.exact.data()!.search : this.store.search(),
  );

  readonly isSearching = computed(() => {
    const answered = this.store.answeredWords();

    // Without the server the words are searched on this device, at once.
    return !this.store.isOffline() && answered !== null && answered !== this.text();
  });

  readonly hasResults = computed(() => !this.isSearching() && (this.answeredTotal() ?? 0) > 0);

  /** The list failed while its rows still answer other words, as on a page opened anew. */
  readonly hasFailed = computed(() => this.isSearching() && this.store.list.refreshFailed());

  /** Null while unknown. */
  readonly title = computed(() => {
    const total = this.total();

    if (!this.text() || this.isSearching() || total === null) {
      return null;
    }

    let outcome = this.outcome();

    // With sections there is never one large match (D1, "Search"), so no "strong match" either.
    if (this.hasOwnSections() && outcome?.layout === 'one') {
      outcome = null;
    }

    return resultsTitle(outcome, total, this.text(), this.viewport.isPhone());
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

  private totalInSections(): number | null {
    const { fits, maxg } = this.address.filters();
    const asked = askedNow(this.address);
    const needed = [...(fits ? [this.fits] : []), ...(maxg ? [this.grams] : [])];

    // An answer to other words would count other models.
    if (needed.some((answer) => !answer.data() || answer.loadedFor() !== asked)) {
      return null;
    }

    const fitAnswer = fits ? this.fits.data() : undefined;
    const gramAnswer = maxg ? this.grams.data() : undefined;

    return countModels(
      fitAnswer?.fits,
      fitAnswer?.cannot_judge,
      fitAnswer?.does_not_fit,
      gramAnswer?.matches,
      gramAnswer?.no_estimate,
      gramAnswer?.material_unknown,
    );
  }

  private totalInKeptSections(): number | null {
    const view = this.store.offlineView();

    // With nothing kept on this device, or no kept answer for the filter, nothing is known.
    if (!view || view.missing || this.store.totalKept() === 0) {
      return null;
    }

    return countModels(
      view.fits?.fits,
      view.fits?.cannot_judge,
      view.fits?.does_not_fit,
      view.grams?.matches,
      view.grams?.no_estimate,
      view.grams?.material_unknown,
      view.unchecked,
    );
  }

  searchExactly(): void {
    this.exactWords.set(this.text());
  }
}
