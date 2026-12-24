/**
 * Keeps the list's filters in the address: each change is a step in the history. When the list for
 * a step doesn't load, the old rows stay, the address goes back to them and a message offers to try
 * again (D0, "Lists").
 */
import { Location } from '@angular/common';
import { effect, inject, untracked } from '@angular/core';
import { Router } from '@angular/router';

import { Toasts } from '../../../shared/ui/toast';
import { filamentLinks } from '../data/filament-links';
import { FilamentStore } from '../data/filament-store';
import { ListView, SHOWN_STEP, queryFromView } from '../data/list-address';

export class ListNavigation {
  private readonly router = inject(Router);

  private readonly location = inject(Location);

  private readonly toasts = inject(Toasts);

  private readonly store = inject(FilamentStore);

  /** Only a step that was made here is taken back; anything else would leave the page. */
  private hasChanged = false;

  constructor() {
    effect(() => {
      const list = this.store.list;

      if (list.refreshFailed() && list.outdated() && this.hasChanged) {
        untracked(() => this.undoFailedStep());
      }
    });
  }

  /** A change of search, filter or order starts at the first rows again. */
  change(view: ListView): void {
    this.hasChanged = true;
    void this.router.navigate([filamentLinks.filament], { queryParams: queryFromView(view) });
  }

  /** "Show 24 more" is written to the address without a step. */
  showMore(view: ListView, shown: number): void {
    void this.router.navigate([filamentLinks.filament], {
      queryParams: queryFromView(view, Math.max(shown, SHOWN_STEP)),
      replaceUrl: true,
    });
  }

  private undoFailedStep(): void {
    const failed = this.router.url;

    this.hasChanged = false;

    this.location.back();
    this.toasts.error('The spools didn’t load.', {
      action: {
        label: 'Try again',
        run: () => {
          this.hasChanged = true;
          void this.router.navigateByUrl(failed);
        },
      },
    });
  }
}
