/** A search without a result: boards G23, G28, G71.9, G75 and G76. */
import { DOCUMENT, NgTemplateOutlet } from '@angular/common';
import { Component, computed, inject, input } from '@angular/core';
import { Router, RouterLink } from '@angular/router';
import { forkJoin, of, catchError } from 'rxjs';

import { AiState } from '../../../core/ai/ai-state';
import { ApiClient } from '../../../core/api/api-client';
import type { components } from '../../../core/api/generated/api';
import { createResource } from '../../../core/data/resource';
import { readItemAnswers } from '../../../core/saves/item-answers';
import { SaveActions } from '../../../core/saves/save-actions';
import { Connection } from '../../../core/shell/connection';
import { focusPageTitle } from '../../../core/shell/page-title-focus';
import { ShellSearch } from '../../../core/shell/shell-search';
import { Viewport } from '../../../core/shell/viewport';
import { Icon } from '../../../shared/ui/icon/icon';
import { DemoMark } from '../../../shared/ui/numbers/demo-mark';
import { SampleMark } from '../../../shared/ui/numbers/sample-mark';
import { MovesFocusOn, keepFocusNear } from '../../../shared/ui/surface';
import { Toasts } from '../../../shared/ui/toast';
import { LibraryAddress } from '../data/library-address';
import { libraryLinks } from '../data/library-links';
import { catalogueQuery } from '../data/library-query';
import { LibraryStore } from '../data/library-store';
import { appliedFilters } from '../filters/applied-filters';
import { LibraryChanges } from '../tags/library-changes';
import { FilterRemoval, filterRemoval, withoutFilterText } from './search-words';

type Schemas = components['schemas'];

type SuggestedTag = Schemas['SuggestedTagMatch'];

type Archived = Schemas['ArchivedMatch'];

type Done = Schemas['Done'];

/** At most this many buttons that remove one filter; then "Remove all filters". */
const MOST_REMOVALS = 3;

@Component({
  selector: 'app-nothing-found',
  imports: [DemoMark, Icon, MovesFocusOn, NgTemplateOutlet, RouterLink, SampleMark],
  templateUrl: './nothing-found.html',
  host: { class: 'block' },
})
export class NothingFound {
  readonly words = input.required<string>();

  /** The words are searched as typed, so what is offered instead is looked up that way too. */
  readonly exact = input(false);

  private readonly router = inject(Router);

  private readonly api = inject(ApiClient);

  private readonly ai = inject(AiState);

  private readonly address = inject(LibraryAddress);

  private readonly store = inject(LibraryStore);

  private readonly search = inject(ShellSearch);

  private readonly saves = inject(SaveActions);

  private readonly toasts = inject(Toasts);

  private readonly changes = inject(LibraryChanges);

  private readonly document = inject(DOCUMENT);

  protected readonly viewport = inject(Viewport);

  protected readonly connection = inject(Connection);

  protected readonly links = libraryLinks;

  /** What to offer instead. Without the server nothing is claimed. */
  private readonly near = createResource({
    params: () => {
      const question = this.address.question();

      if (!question || this.connection.isOffline()) {
        return undefined;
      }

      // The filters about filament and grams aren't the library's: it can't look without them.
      // Neither is an order: only how many there are counts.
      const { fits_on_hand, loaded_only, max_grams, estimates, sort, reverse, ...query } =
        catalogueQuery(question);

      return this.exact() ? { ...query, exact: true } : query;
    },
    load: (query) =>
      forkJoin({
        misses: this.api.get('/api/v1/library/near-misses', { query }),
        choices: this.api
          .get('/api/v1/library/choices', { query })
          .pipe(catchError(() => of(null))),
      }),
  });

  private readonly misses = computed(() => this.near.data()?.misses ?? null);

  protected readonly tags = computed(() => {
    const suggestions = this.misses()?.suggested_tags ?? [];

    return this.ai.tags() ? suggestions : suggestions.filter((tag) => tag.origin === 'rule');
  });

  protected readonly archived = computed(() => this.misses()?.archived ?? []);

  private readonly filtersOn = computed(() => this.misses()?.without_filters ?? []);

  protected readonly isFiltered = this.address.isNarrowed;

  /**
   * The near misses are counted without the estimate filter, which the library can't answer. With
   * that filter on, no count of them is true.
   */
  private readonly hasEstimateFilter = computed(() => this.address.filters().estimate.length > 0);

  protected readonly filterText = computed(() => {
    const misses = this.misses();

    if (this.hasEstimateFilter()) {
      return this.hasOtherFilters()
        ? 'You only looked in models with these filters.'
        : 'You only looked in models with this filter.';
    }

    if (!misses || misses.without_filters.length === 0) {
      return null;
    }

    return withoutFilterText(
      misses.without_filters,
      this.near.data()!.choices,
      this.address.filters(),
      misses.without_any_filter,
      this.tags()[0]?.tag ?? null,
    );
  });

  protected readonly removals = computed<FilterRemoval[]>(() => {
    if (this.hasEstimateFilter()) {
      return [{ label: 'Remove the estimate filter', changes: { estimate: [] } }];
    }

    return this.filtersOn()
      .slice(0, MOST_REMOVALS)
      .map((one) => filterRemoval(one, this.address.filters(), this.near.data()?.choices ?? null));
  });

  /** Besides the estimate filter, which the near misses can't count. */
  private readonly hasOtherFilters = computed(() => {
    const names = { tag: {}, collection: {} };
    const applied = appliedFilters(this.address.filters(), names, [], this.address.place().kind);

    return applied.some((filter) => filter.id !== 'estimate');
  });

  protected readonly hasMoreFilters = computed(() =>
    this.hasEstimateFilter() ? this.hasOtherFilters() : this.filtersOn().length > 1,
  );

  /** Said without a filter, once it is known what else there is. */
  protected readonly nothingText = computed(() => {
    const misses = this.misses();

    if (!misses || this.isFiltered()) {
      return null;
    }

    const first = 'No name, other name, part, tag or note has this word.';
    const hasMore = misses.suggested_tags.length > 0 || this.archived().length > 0;

    return hasMore ? first : `${first} No suggested tag or archived model has it either.`;
  });

  protected remove(changes: Parameters<LibraryAddress['set']>[0]): void {
    void this.address.set(changes);
  }

  protected removeAll(): void {
    void this.address.clearFilters();
  }

  protected clearSearch(): void {
    // The title of the list only shows once the words are gone.
    void this.search.showAllModels().then(() => setTimeout(() => focusPageTitle(this.document)));
  }

  protected otherWords(): void {
    this.search.focus();
  }

  /** Saves the tag and takes off the filters that would hide the model; Undo brings both back. */
  protected acceptTag(tag: SuggestedTag): void {
    const filteredUrl = this.router.url;
    const wasFiltered = this.isFiltered();
    let clearedUrl: string | null = null;

    void this.saves.run<Done>({
      doing: `the tag of ${tag.model_name}`,
      notDone: 'The tag isn’t saved.',
      send: (idempotencyKey) =>
        this.api.post('/api/v1/library/tag-proposals/{proposal_id}/decision', {
          path: { proposal_id: tag.proposal_id },
          body: { accept: true },
          idempotencyKey,
        }),
      readStored: (result) => of(result as unknown as Done),
      done: (answer) => {
        // A late answer must not change the filters of a page or a search opened since.
        if (wasFiltered && this.isSameSearch(filteredUrl)) {
          void this.address.clearFilters().then(() => (clearedUrl = this.router.url));
        }

        this.store.refresh();

        // Without an entry nothing changed on the model, so there is nothing to undo.
        const eventId = answer?.event_id;
        const undone = () => {
          if (clearedUrl) {
            this.putFiltersBack(filteredUrl, clearedUrl);
          }
        };

        return {
          text: 'Tag added',
          undo: eventId ? this.changes.undoAction(eventId, undone) : undefined,
        };
      },
    });
  }

  /** The same list and the same words, whatever its filters and order are by now. */
  private isSameSearch(url: string): boolean {
    const then = this.router.parseUrl(url);
    const now = this.router.parseUrl(this.router.url);

    return (
      url.split('?')[0] === this.router.url.split('?')[0] &&
      then.queryParams['q'] === now.queryParams['q']
    );
  }

  /**
   * Goes by the router: the page that asked may be gone, and its address with it. Only what
   * clearing took off comes back, and only while its search is still the open one.
   */
  private putFiltersBack(filteredUrl: string, clearedUrl: string): void {
    // Nothing was done since, so the address from before is the whole answer.
    if (this.router.url === clearedUrl) {
      void this.router.navigateByUrl(filteredUrl);
      return;
    }

    if (!this.isSameSearch(clearedUrl)) {
      return;
    }

    const before = this.router.parseUrl(filteredUrl).queryParams;
    const cleared = this.router.parseUrl(clearedUrl).queryParams;
    const current = this.router.parseUrl(this.router.url);
    const takenOff = Object.entries(before).filter(([name]) => !(name in cleared));

    current.queryParams = { ...current.queryParams, ...Object.fromEntries(takenOff) };
    void this.router.navigateByUrl(current);
  }

  protected putBack(model: Archived): void {
    void this.saves.run({
      doing: `putting back ${model.model_name}`,
      notDone: `${model.model_name} isn’t put back.`,
      send: (idempotencyKey) =>
        this.api.post('/api/v1/catalogue/archive', {
          body: { model_ids: [model.model_id], archived: false },
          idempotencyKey,
        }),
      readStored: (result) => of(result),
      done: (result) => {
        const refusal = readItemAnswers(result)?.failed[0];

        if (refusal) {
          this.toasts.error(refusal.problem.detail);
          return;
        }

        this.store.refresh();
        this.near.reload();

        return { text: `${model.model_name} is back in the library` };
      },
    });
  }

  protected followFocus(control: HTMLButtonElement): void {
    // The owner can return here at any point before the refreshed results take the row away.
    keepFocusNear(control);
  }
}
