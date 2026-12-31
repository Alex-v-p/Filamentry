/** The grid of tiles, with the large first one where D1 "Layout by width" allows it. */
import { Component, computed, input } from '@angular/core';

import { MODELS_AT_ONCE, type ModelSummary } from '../data/library-types';
import type { TileContext } from './facts-line';
import { ModelTile } from './model-tile';

@Component({
  selector: 'app-tile-grid',
  imports: [ModelTile],
  template: `
    <div
      class="grid grid-cols-2 gap-x-3.5 gap-y-6 min-[600px]:grid-cols-3 min-[600px]:gap-x-5 min-[600px]:gap-y-8 min-[900px]:grid-cols-2 min-[900px]:gap-x-6 min-[900px]:gap-y-9 min-[1100px]:grid-cols-3"
    >
      @for (model of ordered(); track model.id) {
        <app-model-tile
          [class]="
            model === featured()
              ? 'col-span-2 min-[600px]:row-span-2 min-[900px]:max-[1099px]:row-span-1'
              : ''
          "
          [large]="model === featured()"
          [model]="model"
          [listedIds]="listedIds()"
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

  // Keep the first page in place when more tiles are appended.
  protected readonly featured = computed(() =>
    this.hasLargeFirst()
      ? this.models()
          .slice(0, MODELS_AT_ONCE)
          .find((model) => model.preview_state === 'ready' && !!model.preview_file_id)
      : undefined,
  );

  protected readonly ordered = computed(() => {
    const featured = this.featured();
    const models = this.models();

    return featured && featured !== models[0]
      ? [featured, ...models.filter((model) => model !== featured)]
      : models;
  });

  protected readonly listedIds = computed(() => this.ordered().map((model) => model.id));
}
