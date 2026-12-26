/** One sheet of paper with its labels, on screen and on paper alike; `--mm` sets the scale. */
import { Component, computed, input } from '@angular/core';

import type { SpoolLabel } from './label-data';
import { LabelPage, Sheet, cellPosition } from './label-sheets';

/** From this many letters a name takes the smaller size, so that it fits on two lines. */
const LONG_NAME = 30;

@Component({
  selector: 'app-label-page',
  host: {
    class: 'relative block overflow-hidden',
    // Paper is white and print is black in every theme.
    '[style.background]': "'white'",
    '[style.color]': "'black'",
    '[style.width]': 'size(sheet().pageWidth)',
    '[style.height]': 'size(sheet().pageHeight)',
  },
  template: `
    @for (cell of cells(); track $index) {
      @if (cell.label || cell.isUsed || showsBlank()) {
        <div
          class="absolute box-border flex flex-col justify-center overflow-hidden"
          [class.border]="showsOutlines() || sheet().hasCuttingLines"
          [class.border-dashed]="true"
          [class.border-current]="sheet().hasCuttingLines"
          [class.border-line]="!sheet().hasCuttingLines"
          [style.left]="size(cell.left)"
          [style.top]="size(cell.top)"
          [style.width]="size(sheet().labelWidth)"
          [style.height]="size(sheet().labelHeight)"
          [style.padding]="size(2)"
          [style.line-height]="1.2"
        >
          @if (cell.label; as label) {
            @if (codesOnly()) {
              <b class="text-center" [style.font-size]="size(9)">{{ label.code }}</b>
            } @else {
              <b [style.font-size]="size(5)">{{ label.code }}</b>

              <b
                class="line-clamp-2 wrap-anywhere"
                [style.font-size]="size(label.name.length > longName ? 3.45 : 3.7)"
              >
                {{ label.name }}
              </b>

              <span [style.font-size]="size(3.1)">{{ label.filament }}, {{ label.empty }}</span>
            }
          } @else if (cell.isUsed && showsOutlines()) {
            <span
              class="m text-center print:hidden"
              [style.font-size]="size(codesOnly() ? 9 : 3.4)"
            >
              {{ usedWords() }}
            </span>
          }
        </div>
      }
    }
  `,
})
export class LabelPageView {
  readonly sheet = input.required<Sheet>();

  readonly page = input.required<LabelPage<SpoolLabel>>();

  /** The dashed lines of the preview; they are never printed on a sheet of labels. */
  readonly showsOutlines = input(true);

  /** The small picture of a sheet on a phone. */
  readonly codesOnly = input(false);

  readonly usedWords = input('Already used');

  protected readonly longName = LONG_NAME;

  protected readonly showsBlank = computed(
    () => this.showsOutlines() || this.sheet().hasCuttingLines,
  );

  protected readonly cells = computed(() => {
    const { cells, used } = this.page();

    return cells.map((label, index) => ({
      label,
      isUsed: index < used,
      ...cellPosition(this.sheet(), index),
    }));
  });

  protected size(millimetres: number): string {
    return `calc(var(--mm) * ${millimetres})`;
  }
}
