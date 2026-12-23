import { Component, booleanAttribute, input } from '@angular/core';

/** A large number with the words that say how sure it is underneath (board P12). */
@Component({
  selector: 'app-figure',
  host: { class: 'block' },
  template: `
    <div class="row g16">
      <p
        class="num"
        [class.m]="value() === null || value() === 'Unknown'"
        [class.text-warn]="isShort()"
      >
        {{ value() ?? 'Unknown' }}
      </p>

      <ng-content select="app-hatch" />
    </div>

    <div class="s m">
      <ng-content />
    </div>
  `,
})
export class Figure {
  /** `null` is written as "Unknown". */
  readonly value = input.required<string | null>();

  /** Too little: written as "16 g short", in the warning colour. */
  readonly isShort = input(false, { transform: booleanAttribute });
}
