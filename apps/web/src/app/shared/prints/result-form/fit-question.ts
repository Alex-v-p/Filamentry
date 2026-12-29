import { Component, computed, input, output } from '@angular/core';

import type { FitResult } from './api-types';

const FITS: readonly { value: FitResult; text: string }[] = [
  { value: 'fit_confirmed', text: 'Fits' },
  { value: 'poor_fit', text: 'Doesn’t fit' },
  { value: 'untested', text: 'Not sure yet' },
];

/** "Does it fit?" */
@Component({
  selector: 'app-fit-question',
  host: { class: 'field' },
  template: `
    <span class="lab">Does it fit?</span>

    <div class="seg self-start max-w-full" role="group" [attr.aria-label]="label()">
      @for (choice of choices; track choice.value) {
        <button
          type="button"
          class="min-h-11 min-w-0 flex-1 justify-center px-2 text-center leading-tight"
          [attr.aria-pressed]="choice.value === fit()"
          [attr.aria-disabled]="locked() || null"
          (click)="choose(choice.value)"
        >
          {{ choice.text }}
        </button>
      }
    </div>
  `,
})
export class FitQuestion {
  readonly fit = input.required<FitResult>();

  /** The part, when the list has several. */
  readonly part = input<string | null>(null);

  readonly locked = input(false);

  readonly chosen = output<FitResult>();

  protected readonly choices = FITS;

  protected readonly label = computed(() =>
    this.part() ? `Does ${this.part()} fit?` : 'Does it fit?',
  );

  protected choose(value: FitResult): void {
    if (!this.locked()) {
      this.chosen.emit(value);
    }
  }
}
