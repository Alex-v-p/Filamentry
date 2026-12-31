/**
 * The list view (board G41): the same models as rows of facts. Not on a phone; from 900 to 1099 px
 * without Collection and Size.
 */
import { Component, inject, input } from '@angular/core';

import { LibraryAddress } from '../data/library-address';
import type { ModelSummary, SortOrder } from '../data/library-types';
import { ModelTableRow } from './model-table-row';

/** Hidden in the narrow desktop form (D1, "Layout by width"). */
export const WIDE_ONLY = 'min-[900px]:max-[1099px]:hidden';

@Component({
  selector: 'app-model-table',
  imports: [ModelTableRow],
  host: { class: 'block' },
  template: `
    <!-- Below 1440 px the columns have to fit beside the contents list, so the table is tighter. -->
    <table
      class="t panel s max-[1439px]:[&_td]:px-1.5 max-[1439px]:[&_th]:px-1.5 max-[1439px]:[&_th_.btn]:px-1.5 max-[1439px]:[&_tr>:first-child]:pl-3 max-[1439px]:[&_tr>:last-child]:pr-1.5"
    >
      <thead>
        <tr>
          <th scope="col" [attr.aria-sort]="direction('name')">
            <button type="button" class="btn sm quiet -ml-3" (click)="sort('name')">Name</button>
          </th>

          <th scope="col" [class]="wideOnly">Collection</th>

          <th scope="col">Material</th>

          <th scope="col" [class]="wideOnly">Size</th>

          <th scope="col">Revision that fits</th>

          <th scope="col" [attr.aria-sort]="direction('last_printed')">
            <button type="button" class="btn sm quiet -ml-3" (click)="sort('last_printed')">
              Last print
            </button>
          </th>

          <th scope="col" class="r" [attr.aria-sort]="direction('least_filament')">
            <button type="button" class="btn sm quiet" (click)="sort('least_filament')">
              Filament
            </button>
          </th>

          <th scope="col">
            <span class="sr">More</span>
          </th>
        </tr>
      </thead>

      <tbody>
        @for (model of models(); track model.id) {
          <tr appModelTableRow [model]="model" [models]="models()"></tr>
        }
      </tbody>
    </table>
  `,
})
export class ModelTable {
  readonly models = input.required<readonly ModelSummary[]>();

  protected readonly address = inject(LibraryAddress);

  protected readonly wideOnly = WIDE_ONLY;

  /** A second click turns the order round. */
  protected sort(order: SortOrder): void {
    const current = this.address.order();

    void this.address.sortBy(order, current.order === order && !current.reversed);
  }

  protected direction(order: SortOrder): 'ascending' | 'descending' | null {
    const current = this.address.order();

    if (current.order !== order) {
      return null;
    }

    // "Name, A to Z" and "Least filament first" rise; "Last printed first" falls.
    const rises = order !== 'last_printed';

    return rises === !current.reversed ? 'ascending' : 'descending';
  }
}
