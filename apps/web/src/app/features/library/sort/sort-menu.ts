/** The sort button and its menu: board G40, and "View" of Recently opened (G52.12). */
import { Component, computed, inject, input } from '@angular/core';

import { Connection } from '../../../core/shell/connection';
import { Viewport } from '../../../core/shell/viewport';
import { Icon } from '../../../shared/ui/icon/icon';
import { MenuEntry, Surfaces, openMenu } from '../../../shared/ui/surface';
import { LibraryAddress, LibraryView } from '../data/library-address';
import { LibrarySelection } from '../select/library-selection';
import { orderWords, sortChoices } from './sort-words';

@Component({
  selector: 'app-sort-menu',
  imports: [Icon],
  host: { class: 'inline-flex flex-none' },
  template: `
    <button type="button" class="btn sm quiet" aria-haspopup="menu" (click)="open($event)">
      {{ words() }}

      <app-icon name="down" [size]="15" />
    </button>
  `,
})
export class SortMenu {
  /** "View" of Recently opened: how it shows, but no order. */
  readonly viewOnly = input(false);

  private readonly address = inject(LibraryAddress);

  private readonly surfaces = inject(Surfaces);

  private readonly viewport = inject(Viewport);

  private readonly connection = inject(Connection);

  private readonly selection = inject(LibrarySelection, { optional: true });

  protected readonly words = computed(() =>
    this.viewOnly() ? 'View' : orderWords(this.address.order()),
  );

  /** A phone always shows the grid; rows of grams and fits have one form. */
  private readonly hasViews = computed(() => {
    const { fits, maxg } = this.address.filters();

    return !this.viewport.isPhone() && !fits && !maxg;
  });

  protected open(event: Event): void {
    openMenu(this.surfaces, {
      title: this.viewOnly() ? 'View' : 'Sort and view',
      origin: event.currentTarget as HTMLElement,
      entries: this.entries(),
      width: 270,
    });
  }

  private entries(): MenuEntry[] {
    const groups: MenuEntry[][] = [];

    if (!this.viewOnly()) {
      groups.push(this.orderEntries());
    }

    if (this.hasViews()) {
      groups.push([{ group: 'Show as' }, this.viewEntry('grid'), this.viewEntry('list')]);
    }

    const entries = groups.flat();
    const { selection } = this;

    if (selection) {
      const select: MenuEntry = {
        text: 'Select models',
        icon: 'check',
        unavailable: this.connection.isOffline() ? 'Needs a connection' : undefined,
        run: () => selection.start(),
      };

      entries.push(...(entries.length ? ['separator' as const] : []), select);
    }

    return entries;
  }

  private orderEntries(): MenuEntry[] {
    const current = this.address.order();
    const hasWords = !!this.address.filters().q.trim();

    return [
      { group: 'Sort by' },
      ...sortChoices(hasWords).map((choice) => {
        const chosen = current.order === choice.order;

        return {
          // A turned order shows there as chosen, with its own words.
          text: chosen ? orderWords(current) : choice.words,
          hint: choice.hint,
          chosen,
          run: () => void this.address.sortBy(choice.order),
        };
      }),
    ];
  }

  private viewEntry(view: LibraryView): MenuEntry {
    return {
      text: view === 'grid' ? 'Grid' : 'List',
      chosen: this.address.view() === view,
      run: () => void this.address.setView(view),
    };
  }
}
