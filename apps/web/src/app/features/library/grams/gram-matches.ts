/** The models that match "Filament needed", in the order of the sort. */
import { Component, computed, input } from '@angular/core';

import { GramRowView } from './gram-row';
import type { GramRow } from './gram-text';

@Component({
  selector: 'app-gram-matches',
  imports: [GramRowView],
  host: { class: 'block' },
  template: `
    @if (rows().length > 0) {
      <ul class="panel px-5 max-md:px-3.5">
        @for (row of rows(); track row.model.id) {
          <li class="border-line [&+li]:border-t">
            <app-gram-row [row]="row" [listedIds]="listedIds()" />
          </li>
        }
      </ul>
    }
  `,
})
export class GramMatches {
  readonly rows = input.required<readonly GramRow[]>();

  protected readonly listedIds = computed(() => this.rows().map((row) => row.model.id));
}
