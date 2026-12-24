/** A search without a result: boards G23, G28, G71.9, G75 and G76. */
import { DOCUMENT, NgTemplateOutlet } from '@angular/common';
import { Component, computed, inject, input } from '@angular/core';
import { RouterLink } from '@angular/router';
import { forkJoin, of, catchError } from 'rxjs';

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
import { Toasts } from '../../../shared/ui/toast';
import { LibraryAddress } from '../data/library-address';
import { libraryLinks } from '../data/library-links';
import { catalogueQuery } from '../data/library-query';
import { LibraryStore } from '../data/library-store';
import { filterRemoval, withoutFilterText } from './search-words';

type Schemas = components['schemas'];

type SuggestedTag = Schemas['SuggestedTagMatch'];

type Archived = Schemas['ArchivedMatch'];

/** At most this many buttons that remove one filter; then "Remove all filters". */
const MOST_REMOVALS = 3;

@Component({
  selector: 'app-nothing-found',
  imports: [DemoMark, Icon, NgTemplateOutlet, RouterLink, SampleMark],
  templateUrl: './nothing-found.html',
  host: { class: 'block' },
})
export class NothingFound {
  readonly words = input.required<string>();

  private readonly api = inject(ApiClient);

  private readonly address = inject(LibraryAddress);

  private readonly store = inject(LibraryStore);

  private readonly search = inject(ShellSearch);

  private readonly saves = inject(SaveActions);

  private readonly toasts = inject(Toasts);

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

      return query;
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

  protected readonly tags = computed(() => this.misses()?.suggested_tags ?? []);

  protected readonly archived = computed(() => this.misses()?.archived ?? []);

  private readonly filtersOn = computed(() => this.misses()?.without_filters ?? []);

  protected readonly isFiltered = this.address.isNarrowed;

  protected readonly filterText = computed(() => {
    const misses = this.misses();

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

  protected readonly removals = computed(() =>
    this.filtersOn()
      .slice(0, MOST_REMOVALS)
      .map((one) => filterRemoval(one, this.address.filters(), this.near.data()?.choices ?? null)),
  );

  protected readonly hasMoreFilters = computed(() => this.filtersOn().length > 1);

  /** Said without a filter, once it is known what else there is. */
  protected readonly nothingText = computed(() => {
    if (!this.misses() || this.isFiltered()) {
      return null;
    }

    const first = 'No name, other name, part, tag or note has this word.';
    const hasMore = this.tags().length > 0 || this.archived().length > 0;

    return hasMore ? first : `${first} No suggested tag or archived model has it either.`;
  });

  protected remove(changes: Parameters<LibraryAddress['set']>[0]): void {
    void this.address.set(changes);
  }

  protected removeAll(): void {
    void this.address.clearFilters();
  }

  protected clearSearch(): void {
    this.search.clear();
    // The title of the list only shows once the words are gone.
    setTimeout(() => focusPageTitle(this.document));
  }

  protected otherWords(): void {
    this.search.focus();
  }

  /** Saves the tag and takes off the filters that would hide the model; Undo brings both back. */
  protected acceptTag(tag: SuggestedTag): void {
    const filters = this.address.filters();
    const wasFiltered = this.isFiltered();
    const decide = (accept: boolean, idempotencyKey: string) =>
      this.api.post('/api/v1/library/tag-proposals/{proposal_id}/decision', {
        path: { proposal_id: tag.proposal_id },
        body: { accept },
        idempotencyKey,
      });

    void this.saves.run({
      doing: `the tag of ${tag.model_name}`,
      notDone: 'The tag isn’t saved.',
      send: (idempotencyKey) => decide(true, idempotencyKey),
      done: () => {
        if (wasFiltered) {
          void this.address.clearFilters();
        }

        this.store.refresh();

        return {
          text: 'Tag added',
          undo: {
            doing: `removing the tag of ${tag.model_name}`,
            notDone: 'Couldn’t undo this.',
            send: (idempotencyKey) => decide(false, idempotencyKey),
            done: () => {
              if (wasFiltered) {
                void this.address.set(filters);
              }

              this.store.refresh();
            },
          },
        };
      },
    });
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
}
