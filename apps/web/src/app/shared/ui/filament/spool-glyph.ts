import { Component, computed, input } from '@angular/core';

import { LIGHT_MARK, markColour, windingRadius } from './spool-geometry';

const RESERVED_VISIBLE_FROM_PX = 64;

/**
 * The spool picture (docs/design/D0.md, "Spool glyph"). It repeats what the text beside it says,
 * so it is hidden from screen readers and never shown without the grams in words.
 */
@Component({
  selector: 'app-spool-glyph',
  host: { class: 'inline-flex flex-none' },
  template: `
    <svg [attr.width]="size()" [attr.height]="size()" viewBox="0 0 100 100" aria-hidden="true">
      <circle
        cx="50"
        cy="50"
        r="46"
        [attr.fill]="netGrams() === null ? 'var(--surface)' : 'var(--flange)'"
        stroke="var(--line-strong)"
        stroke-width="2.5"
        [attr.stroke-dasharray]="netGrams() === null ? '6 5' : null"
      />

      @if (netGrams() === null) {
        @if (colour(); as fill) {
          <circle
            cx="50"
            cy="50"
            r="36"
            fill="none"
            stroke-width="10"
            stroke-dasharray="7 5"
            [attr.stroke]="fill"
          />
        }
      } @else {
        <circle
          cx="50"
          cy="50"
          stroke="var(--fil-ring)"
          stroke-width="1.5"
          [attr.r]="winding()"
          [attr.fill]="colour() ?? 'none'"
        />

        @if (reservedBand(); as band) {
          <circle
            cx="50"
            cy="50"
            fill="none"
            stroke-dasharray="1.2 5.4"
            [attr.r]="band.middle"
            [attr.stroke]="mark()"
            [attr.stroke-width]="band.width"
          />

          <circle
            cx="50"
            cy="50"
            stroke-width="1.5"
            [attr.r]="band.inner"
            [attr.fill]="colour() ?? 'none'"
            [attr.stroke]="innerEdge()"
          />
        }
      }

      <circle
        cx="50"
        cy="50"
        r="12"
        fill="var(--ground)"
        stroke="var(--line-strong)"
        stroke-width="2"
      />
    </svg>
  `,
})
export class SpoolGlyph {
  readonly size = input(44);

  /** The real filament colour as #RRGGBB; null when it is unknown. */
  readonly colour = input<string | null>(null);

  /** Null when the amount is unknown: a dashed ring, never an empty spool. */
  readonly netGrams = input.required<number | null>();

  readonly reservedGrams = input(0);

  /** The spool's nominal grams. */
  readonly fullGrams = input(1000);

  protected readonly winding = computed(() =>
    windingRadius(this.netGrams() ?? 0, this.fullGrams()),
  );

  protected readonly mark = computed(() => markColour(this.colour() ?? '#FFFFFF'));

  /** The edge of the unreserved part is solid white on dark filament (A0). */
  protected readonly innerEdge = computed(() =>
    this.mark() === LIGHT_MARK ? 'white' : this.mark(),
  );

  protected readonly reservedBand = computed(() => {
    const net = this.netGrams();

    if (net === null || this.reservedGrams() <= 0 || this.size() < RESERVED_VISIBLE_FROM_PX) {
      return null;
    }

    const outer = this.winding();
    const inner = windingRadius(net - this.reservedGrams(), this.fullGrams());

    return { inner, middle: (outer + inner) / 2, width: outer - inner };
  });
}
