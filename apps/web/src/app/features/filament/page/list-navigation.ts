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
import { ListView, SHOWN_STEP, queryFromView } from '../data/list-address';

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

  constructor() {
    effect(() => {
      const list = this.store.list;
      const isAnswered = list.updatedAt() !== null && !list.outdated() && !list.refreshFailed();

      if (isAnswered) {
        untracked(() => this.rememberEntry());
      }
    });

    effect(() => {
      const list = this.store.list;

      if (list.refreshFailed() && list.outdated()) {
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

  private rememberEntry(): void {
    // A refresh under an open drawer says nothing about the list's own entry.
    if (pathOf(this.router.url) === filamentLinks.filament) {
      this.address.rowsLoaded();
    }
  }

  private undoFailedStep(): void {
    const tryAgain = this.address.undoStep();

    // Null when the page was opened at this address: there is no step to take back.
    if (tryAgain) {
      this.toasts.error('The spools didn’t load.', {
        action: { label: 'Try again', run: tryAgain },
      });
    }
  }
}
