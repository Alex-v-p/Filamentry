import { Component, input } from '@angular/core';

/** The colour itself in a ring, dashed and empty while unknown. Its name stands next to it. */
@Component({
  selector: 'app-colour-swatch',
  host: { class: 'inline-flex flex-none' },
  template: `
    <svg viewBox="0 0 26 26" aria-hidden="true" [attr.width]="size()" [attr.height]="size()">
      <circle
        cx="13"
        cy="13"
        r="12"
        stroke-width="1.5"
        [attr.fill]="hex() ?? 'none'"
        [attr.stroke]="hex() ? 'var(--fil-ring)' : 'var(--line-strong)'"
        [attr.stroke-dasharray]="hex() || solid() ? null : '4 3'"
      />
    </svg>
  `,
})
export class ColourSwatch {
  readonly hex = input<string | null>(null);

  readonly size = input(26);

  /** An empty ring that isn't dashed: a code that can't be read is not an unknown colour. */
  readonly solid = input(false);
}
