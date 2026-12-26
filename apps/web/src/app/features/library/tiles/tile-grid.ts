/** The grid of tiles, with the large first one where D1 "Layout by width" allows it. */
import { Component, input } from '@angular/core';

import type { ModelSummary } from '../data/library-types';
import type { TileContext } from './facts-line';
import { ModelTile } from './model-tile';

@Component({
  selector: 'app-tile-grid',
  imports: [ModelTile],
  template: `
    <div
      class="grid grid-cols-2 gap-x-3.5 gap-y-6 min-[600px]:grid-cols-3 min-[600px]:gap-x-5 min-[600px]:gap-y-8 min-[900px]:grid-cols-2 min-[900px]:gap-x-6 min-[900px]:gap-y-9 min-[1100px]:grid-cols-3"
    >
      @for (model of models(); track model.id; let first = $first) {
        <app-model-tile
          [class]="
            first && hasLargeFirst()
              ? 'col-span-2 min-[600px]:row-span-2 min-[900px]:max-[1099px]:row-span-1'
              : ''
          "
          [large]="first && hasLargeFirst()"
          [model]="model"
          [context]="context()"
        />
      }
    </div>
  `,
  host: { class: 'block' },
})
export class TileGrid {
  readonly models = input.required<readonly ModelSummary[]>();

  readonly hasLargeFirst = input(false);

  readonly context = input<TileContext>('normal');
}
