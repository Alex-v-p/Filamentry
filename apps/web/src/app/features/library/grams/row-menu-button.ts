/** "…" on a row with a small picture: the items of the tile's menu. */
import { Component, inject, input } from '@angular/core';

import { Icon } from '../../../shared/ui/icon/icon';
import { LibraryAddress } from '../data/library-address';
import { LibraryStore } from '../data/library-store';
import type { ModelSummary } from '../data/library-types';
import { LibrarySelection } from '../select/library-selection';
import { TileMenu } from '../tiles/tile-menu';
import type { GramRow } from './gram-text';

type RowedModel = GramRow['model'];

/** What the menu reads of a model. A row of the catalogue has all of it under other names. */
function asSummary(model: RowedModel): ModelSummary {
  return {
    id: model.id,
    name: model.name,
    favourite: model.favourite,
    print_count: model.good_prints,
    standing: { has_file: model.has_file, needed_parts: model.needed_parts },
  } as ModelSummary;
}

@Component({
  selector: 'app-row-menu-button',
  imports: [Icon],
  host: { class: 'inline-flex flex-none' },
  template: `
    <button
      type="button"
      class="btn sm quiet icon"
      [attr.aria-label]="'More for ' + model().name"
      (click)="open($any($event.currentTarget))"
    >
      <app-icon name="more" />
    </button>
  `,
})
export class RowMenuButton {
  readonly model = input.required<RowedModel>();

  private readonly menu = inject(TileMenu);

  private readonly store = inject(LibraryStore);

  private readonly address = inject(LibraryAddress);

  private readonly selection = inject(LibrarySelection, { optional: true });

  open(origin: HTMLElement): void {
    const model = this.model();
    const listed = this.store.models().find((one) => one.id === model.id);

    this.menu.open(listed ?? asSummary(model), origin, {
      place: this.address.place().kind,
      selection: this.selection,
    });
  }
}
