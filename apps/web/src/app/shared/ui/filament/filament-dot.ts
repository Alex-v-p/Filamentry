import { Component, input } from '@angular/core';

/**
 * The real filament colour. The colour's name always stands in the text beside it. An unknown
 * weight keeps the colour as dashes inside a dashed ring (A0); an unknown colour is the dashed ring
 * alone.
 */
@Component({
  selector: 'app-filament-dot',
  host: { class: 'inline-flex flex-none' },
  template: `
    <svg [attr.width]="size()" [attr.height]="size()" viewBox="0 0 20 20" aria-hidden="true">
      @if (unknownWeight() && colour()) {
        <circle
          cx="10"
          cy="10"
          r="8.5"
          fill="none"
          stroke="var(--line-strong)"
          stroke-width="1.5"
          stroke-dasharray="3 2.5"
        />

        <circle
          cx="10"
          cy="10"
          r="5"
          fill="none"
          stroke-width="2.6"
          stroke-dasharray="2.4 1.5"
          [attr.stroke]="colour()"
        />
      } @else {
        <circle
          cx="10"
          cy="10"
          r="8.5"
          stroke="var(--fil-ring)"
          stroke-width="1.5"
          [attr.fill]="colour() ?? 'none'"
          [attr.stroke-dasharray]="colour() ? null : '3 2.5'"
        />

        @if (colour()) {
          <circle cx="10" cy="10" r="2.8" fill="var(--surface)" stroke="var(--fil-ring)" />
        }
      }
    </svg>
  `,
})
export class FilamentDot {
  readonly size = input(14);

  /** #RRGGBB, or null when the colour is unknown. */
  readonly colour = input<string | null>(null);

  readonly unknownWeight = input(false);
}
