/**
 * A small row with a picture, for lists under the grid: gram rows, "Can't tell", adding models and
 * the archive. The texts are projected; what stands at the right goes in `[rowEnd]`. While models
 * are selected the tick box takes the place of the picture (D1, "Selecting").
 */
import { Component, computed, inject, input } from '@angular/core';
import { RouterLink } from '@angular/router';

import { Connection } from '../../../core/shell/connection';
import { DemoMark } from '../../../shared/ui/numbers/demo-mark';
import { libraryLinks } from '../data/library-links';
import type { ModelSummary } from '../data/library-types';
import { LibrarySelection } from '../select/library-selection';
import { ModelPreview } from '../tiles/model-preview';

/** What the row needs; both a model of the list and a row of the catalogue have it. */
export type RowModel = Pick<
  ModelSummary,
  'id' | 'name' | 'is_demo' | 'preview_state' | 'preview_file_id'
>;

@Component({
  selector: 'app-model-row',
  imports: [DemoMark, ModelPreview, RouterLink],
  // With only the "…" at the end the row never wraps: on a phone it would drop below the picture.
  host: {
    class:
      'group row g16 wrap relative py-3.5 has-[>[rowend]>app-row-menu-button:only-child]:flex-nowrap',
  },
  template: `
    <span class="relative h-[78px] w-[104px] flex-none">
      <span class="tile absolute inset-0">
        <app-model-preview [model]="model()" />
      </span>

      @if (selection && !connection.isOffline()) {
        <label
          class="absolute inset-0 z-10 grid cursor-pointer place-items-center rounded-m bg-[var(--surface)] opacity-0 group-hover:opacity-100 group-has-[:focus-visible]:opacity-100 focus-within:opacity-100 pointer-coarse:pointer-events-none"
          [class.!opacity-100]="isSelecting()"
          [class.!pointer-events-auto]="isSelecting()"
        >
          <input
            type="checkbox"
            class="size-[18px] accent-[var(--ink)]"
            [checked]="isSelected()"
            [attr.aria-label]="'Select ' + model().name"
            (click)="tick($event.shiftKey)"
          />
        </label>
      }
    </span>

    <div class="col g4 min-w-0 flex-1 basis-40">
      <h3 class="t3 [overflow-wrap:anywhere]">
        <a [routerLink]="link()" [attr.data-model-link]="model().id">{{ model().name }}</a>

        <app-demo-mark class="ml-2 whitespace-nowrap empty:hidden" [demo]="model().is_demo" />
      </h3>

      <ng-content />
    </div>

    <ng-content select="[rowEnd]" />
  `,
})
export class ModelRow {
  readonly model = input.required<RowModel>();

  /** The models of the rows around it, in order, for ticking a range. */
  readonly listedIds = input<readonly string[]>([]);

  protected readonly selection = inject(LibrarySelection, { optional: true });

  protected readonly connection = inject(Connection);

  protected readonly link = computed(() => libraryLinks.model(this.model().id));

  protected readonly isSelecting = computed(() => this.selection?.selecting() ?? false);

  protected readonly isSelected = computed(
    () => this.selection?.isSelected(this.model().id) ?? false,
  );

  protected tick(range: boolean): void {
    this.selection?.toggle(this.model().id, this.listedIds(), range);
  }
}
