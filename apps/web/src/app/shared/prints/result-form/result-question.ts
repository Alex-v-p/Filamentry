import { Component, computed, input, output } from '@angular/core';

import { ErrorText } from '../../ui/forms';
import type { Choice } from './answers';

const NAMES: Record<Choice, string> = {
  good: 'Good',
  partly_good: 'Partly good',
  failed: 'Failed',
  cancelled: 'Cancelled',
  unknown: 'Don’t know yet',
  running: 'Still printing',
};

/** "Result": the outcomes as one switch, what isn't an outcome yet beside it. */
@Component({
  selector: 'app-result-question',
  imports: [ErrorText],
  host: { class: 'field' },
  template: `
    <span class="lab">Result</span>

    <div class="row g8 flex-wrap">
      <!-- The switch hides what overflows it, so it asks for the width of its choices, and wraps
        them when even a whole line is too narrow. -->
      <div class="seg flex-[999_1_auto] flex-wrap" role="group" aria-label="Result">
        @for (choice of outcomes(); track choice) {
          <button
            type="button"
            class="grow min-h-11 justify-center whitespace-nowrap"
            [attr.aria-pressed]="choice === result()"
            [attr.aria-disabled]="locked() || null"
            (click)="choose(choice)"
          >
            {{ names[choice] }}
          </button>
        }
      </div>

      <div class="row g8">
        @for (choice of others(); track choice) {
          <button
            type="button"
            class="chip h-11"
            [attr.aria-pressed]="choice === result()"
            [attr.aria-disabled]="locked() || null"
            (click)="choose(choice)"
          >
            {{ names[choice] }}
          </button>
        }
      </div>
    </div>

    @if (error()) {
      <app-error-text>{{ error() }}</app-error-text>
    }
  `,
})
export class ResultQuestion {
  readonly result = input.required<Choice | null>();

  /** Several parts or pieces: Partly good is one of the answers. */
  readonly hasSeveral = input(false);

  readonly isLog = input(false);

  readonly locked = input(false);

  readonly error = input<string | null>(null);

  readonly chosen = output<Choice>();

  protected readonly names = NAMES;

  protected readonly outcomes = computed<Choice[]>(() =>
    this.hasSeveral()
      ? ['good', 'partly_good', 'failed', 'cancelled']
      : ['good', 'failed', 'cancelled'],
  );

  protected readonly others = computed<Choice[]>(() =>
    this.isLog() ? ['unknown', 'running'] : ['unknown'],
  );

  protected choose(choice: Choice): void {
    if (!this.locked()) {
      this.chosen.emit(choice);
    }
  }
}
