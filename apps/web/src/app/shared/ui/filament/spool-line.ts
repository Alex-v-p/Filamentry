import { Component, computed, input } from '@angular/core';

import { toThousandths } from '../../../core/format/decimal';
import { FilamentDot } from './filament-dot';
import { SpoolGlyph } from './spool-glyph';
import { spoolText } from './spool-text';

/** Only for drawing; every amount that is written or calculated stays an exact decimal. */
function drawnGrams(value: string | null): number | null {
  const thousandths = toThousandths(value);

  return thousandths === null ? null : Number(thousandths) / 1000;
}

/** A spool: its picture together with its name and grams, because the picture never stands alone. */
@Component({
  selector: 'app-spool-line',
  imports: [FilamentDot, SpoolGlyph],
  host: { class: 'inline-flex min-w-0' },
  template: `
    <span
      class="inline-flex min-w-0 items-center"
      [class]="layout() === 'below' ? 'flex-col gap-2 text-center' : 'gap-3'"
    >
      @if (picture() === 'glyph') {
        <app-spool-glyph
          [size]="size()"
          [colour]="colour()"
          [netGrams]="netGrams()"
          [reservedGrams]="drawnReserved()"
          [fullGrams]="fullGrams()"
        />
      } @else {
        <app-filament-dot [colour]="colour()" [unknownWeight]="netGrams() === null" />
      }

      <span class="min-w-0 wrap-anywhere">
        @if (name()) {
          <span class="b block">{{ name() }}</span>
        }

        <span class="s m block">{{ text() }}</span>
      </span>
    </span>
  `,
})
export class SpoolLine {
  readonly name = input('');

  /** The real filament colour as #RRGGBB; null when it is unknown. */
  readonly colour = input.required<string | null>();

  readonly onSpoolGrams = input.required<string | null>();

  readonly reservedGrams = input<string | null>('0');

  readonly fullGrams = input(1000);

  /** A dot stands in for the spool in lists. */
  readonly picture = input<'glyph' | 'dot'>('glyph');

  readonly size = input(44);

  readonly layout = input<'beside' | 'below'>('beside');

  /** Other words than the grams on the spool, such as `"18 g free, 174 g reserved"`. */
  readonly detail = input<string>();

  protected readonly netGrams = computed(() => drawnGrams(this.onSpoolGrams()));

  protected readonly drawnReserved = computed(() => drawnGrams(this.reservedGrams()) ?? 0);

  protected readonly text = computed(
    () =>
      this.detail() ??
      spoolText({
        onSpoolGrams: this.onSpoolGrams(),
        reservedGrams: this.reservedGrams(),
        colour: this.colour(),
      }),
  );
}
