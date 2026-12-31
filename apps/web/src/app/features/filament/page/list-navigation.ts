/**
 * Keeps the list's filters in the address: each change is a step in the history. When the list for
 * a step doesn't load, the old rows stay, the address goes back to them and a message offers to try
 * again (D0, "Lists").
 */
import { effect, inject, untracked } from '@angular/core';
import { Router } from '@angular/router';

import { listFilter, oneFlag, textFilter, urlFilters } from '../../../core/data/url-filters';
import { pathOf } from '../../../shared/ui/surface/surface-history';
import { Toasts } from '../../../shared/ui/toast';
import { filamentLinks } from '../data/filament-links';
import { FilamentStore } from '../data/filament-store';
import type { FilamentList } from '../data/filament-types';
import { ListView, SHOWN_STEP, queryFromView, serverView } from '../data/list-address';

/** What in the address asks for other rows; "Show 24 more" doesn't. */
const QUESTION_IN_ADDRESS = {
  q: textFilter(),
  material: listFilter(),
  colour: listFilter(),
  free: textFilter(),
  needs: oneFlag(),
  loaded: oneFlag(),
  usedup: oneFlag(),
  sort: textFilter(),
};

export class ListNavigation {
  private readonly router = inject(Router);

  private readonly toasts = inject(Toasts);

  private readonly store = inject(FilamentStore);

  /** Only for knowing which entry of the history the rows on screen belong to. */
  private readonly address = urlFilters(QUESTION_IN_ADDRESS);

  /**
   * `wanted` is the view that the address asks for. `isAnswered` says that the page can show it
   * from what it has, so that there is nothing to take back.
   */
  constructor(
    private readonly wanted: () => ListView,
    private readonly isShownAnyway: () => boolean,
  ) {
    effect(() => {
      const list = this.store.list;
      const data = list.data();
      const isAnswered =
        list.updatedAt() !== null &&
        !list.outdated() &&
        !list.refreshFailed() &&
        !!data &&
        this.answersView(data);

      if (isAnswered) {
        untracked(() => this.rememberEntry());
      }
    });

    // Rows from what was loaded before are on screen too, so a failed step goes back to them.
    effect(() => {
      if (this.isShownAnyway()) {
        untracked(() => this.rememberEntry());
      }
    });

    effect(() => {
      const list = this.store.list;

      // While it is busy, the failure can still be the one of an earlier visit.
      const hasFailed = list.refreshFailed() && list.outdated() && !list.busy();

      if (hasFailed && !this.isShownAnyway()) {
        untracked(() => this.undoFailedStep());
      }
    });
  }

  /** A change of search, filter or order starts at the first rows again. */
  change(view: ListView): void {
    void this.router.navigate([filamentLinks.filament], { queryParams: queryFromView(view) });
  }

  /** "Show 24 more" is written to the address without a step. */
  showMore(view: ListView, shown: number): void {
    void this.router.navigate([filamentLinks.filament], {
      queryParams: queryFromView(view, Math.max(shown, SHOWN_STEP)),
      replaceUrl: true,
    });
  }

  /** The store keeps the last visit's rows, which can answer another address than this one. */
  private answersView(list: FilamentList): boolean {
    const asked = JSON.stringify(this.store.questionOf(list));

    return asked === JSON.stringify(serverView(this.wanted()));
  }

  private rememberEntry(): void {
    // A refresh under an open drawer says nothing about the list's own entry.
    if (pathOf(this.router.url) === filamentLinks.filament) {
      this.address.rowsLoaded();
    }
  }

  private undoFailedStep(): void {
    const stepBack = this.address.undoStep();
    const data = this.store.list.data();

    // Nothing to take back and the rows answer this address: LoadState says how old they are.
    if (!stepBack && data && this.answersView(data)) {
      return;
    }

    const tryAgain = stepBack ?? (() => this.store.list.reload());

    this.toasts.error('The spools didn’t load.', {
      action: { label: 'Try again', run: tryAgain },
    });
  }
}
