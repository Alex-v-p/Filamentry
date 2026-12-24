/** The results of a search: boards A3, A5, G22 to G24, G28, G75 and G76. */
import { Component, computed, inject, input, linkedSignal } from '@angular/core';

import { ApiClient } from '../../../core/api/api-client';
import { createResource } from '../../../core/data/resource';
import { Viewport } from '../../../core/shell/viewport';
import { ProblemBlock } from '../../../shared/ui/feedback';
import { Icon } from '../../../shared/ui/icon/icon';
import { ShowMore } from '../../../shared/ui/lists/show-more';
import { LibraryAddress } from '../data/library-address';
import { CatalogueQuery, catalogueQuery } from '../data/library-query';
import { LibraryStore } from '../data/library-store';
import { ModelTable } from '../list/model-table';
import { SaveSearch } from '../saved/save-search';
import { ModelTile } from '../tiles/model-tile';
import { LargeMatch } from './large-match';
import { NothingFound } from './nothing-found';
import { SearchOpenings } from './search-openings';
import { correctionLine, matchedLine, reasonPhrase, resultsTitle } from './search-words';

/** At most this many models under "Related". */
const MOST_RELATED = 6;

/** The most that "Search for … anyway" lists. */
const EXACT_LIMIT = 200;

@Component({
  selector: 'app-search-results',
  imports: [Icon, LargeMatch, ModelTable, ModelTile, NothingFound, ProblemBlock, ShowMore],
  templateUrl: './search-results.html',
  host: { class: 'block', '(click)': 'onClick($event)' },
})
export class SearchResults {
  /** The words searched for. The models and the outcome are those of `LibraryStore`. */
  readonly text = input.required<string>();

  protected readonly address = inject(LibraryAddress);

  protected readonly store = inject(LibraryStore);

  protected readonly viewport = inject(Viewport);

  private readonly api = inject(ApiClient);

  private readonly saveSearch = inject(SaveSearch);

  private readonly openings = inject(SearchOpenings);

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

  protected readonly exactShown = computed(() => this.exactWords() !== null && !!this.exact.data());

  protected readonly models = computed(() =>
    this.exactShown() ? this.exact.data()!.items : this.store.models(),
  );

  protected readonly total = computed(() =>
    this.exactShown() ? this.exact.data()!.total : this.store.total(),
  );

  private readonly outcome = computed(() =>
    this.exactShown() ? this.exact.data()!.search : this.store.search(),
  );

  /**
   * The words that the rows on screen answer. Read from the rows themselves: when the words change,
   * the list isn't busy yet and still holds the answer to the words before.
   */
  private readonly answeredWords = computed(() => {
    const question = this.store.list.data()?.question;

    return question ? (JSON.parse(question) as CatalogueQuery).text : null;
  });

  protected readonly isSearching = computed(() => {
    const answered = this.answeredWords();

    // Without the server the words are searched on this device, at once.
    return !this.store.isOffline() && answered !== null && answered !== this.text();
  });

  /** The list failed while its rows still answer other words, as on a page opened anew. */
  protected readonly hasFailed = computed(
    () => this.isSearching() && this.store.list.refreshFailed(),
  );

  protected readonly title = computed(() => {
    const total = this.total();

    return total === null
      ? null
      : resultsTitle(this.outcome(), total, this.text(), this.viewport.isPhone());
  });

  protected readonly matched = computed(() => {
    if (this.viewport.isPhone() || this.total() === 0) {
      return null;
    }

    return matchedLine(this.outcome()?.matched_fields ?? []);
  });

  protected readonly correction = computed(() => correctionLine(this.outcome()?.corrections ?? []));

  protected readonly showsList = computed(
    () => this.address.view() === 'list' && !this.viewport.isPhone(),
  );

  protected readonly clearMatch = computed(() =>
    this.outcome()?.layout === 'one' && !this.showsList() ? (this.models()[0] ?? null) : null,
  );

  protected readonly related = computed(() => this.models().slice(1, 1 + MOST_RELATED));

  protected readonly tiles = computed(() =>
    (this.clearMatch() ? this.related() : this.models()).map((model) => ({
      model,
      phrase: model.reasons[0] ? reasonPhrase(model.reasons[0]) : null,
    })),
  );

  protected showMore(): void {
    if (this.store.moreFailed()) {
      this.store.list.reload();
      return;
    }

    void this.address.showMore();
  }

  protected searchExactly(): void {
    this.exactWords.set(this.text());
  }

  protected save(event: Event): void {
    const question = this.address.question();

    if (question) {
      this.saveSearch.save(question, event.currentTarget as HTMLElement);
    }
  }

  /** A model opened from the results is remembered with the words that led there. */
  protected onClick(event: Event): void {
    // The picture of a large match opens the model too, without being the link Back returns to.
    const link = (event.target as Element).closest('[data-model-link], [data-opens-model]');
    const modelId = link?.getAttribute('data-model-link') ?? link?.getAttribute('data-opens-model');

    if (modelId) {
      this.openings.opened(modelId, this.text());
    }
  }
}
