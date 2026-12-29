import { Component, computed, input, linkedSignal, output } from '@angular/core';

import {
  StepperField,
  SubmitFeedback,
  SubmitFeedbackDirective,
  SubmitFieldDirective,
  SubmitSummary,
} from '../../../shared/ui/forms';

const MOST_COPIES = 99;

/** Copies of a plate, 1 to 99 (board K26.28). Saves nothing. */
@Component({
  selector: 'app-copies-picker',
  imports: [SubmitFeedbackDirective, SubmitFieldDirective, SubmitSummary, StepperField],
  template: `
    <form class="col g12" [appSubmitFeedback]="feedback">
      <app-stepper-field
        appSubmitField="copies"
        submitTarget="input"
        label="Copies"
        [(value)]="copies"
        [least]="least()"
        [most]="most"
      />

      <app-submit-summary [feedback]="feedback" />

      <div class="row g8 wrap">
        <button type="submit" class="btn pri">Done</button>

        <button type="button" class="btn" (click)="cancelled.emit()">Cancel</button>
      </div>
    </form>
  `,
})
export class CopiesPicker {
  readonly value = input.required<number>();

  /** What is printed or printing: copies can't go below it. */
  readonly least = input(1);

  readonly chosen = output<number>();

  readonly cancelled = output<void>();

  protected readonly most = MOST_COPIES;

  protected readonly copies = linkedSignal<number | null>(() => this.value());

  /** For the host's closing question. */
  readonly isChanged = computed(() => this.copies() !== this.value());

  protected readonly mistake = computed(() => {
    const copies = this.copies();

    if (copies === null || !Number.isInteger(copies) || copies > MOST_COPIES) {
      return `Enter a whole number from ${this.least()} to ${MOST_COPIES}.`;
    }

    if (copies < this.least()) {
      return this.least() > 1
        ? `Enter ${this.least()} or more, ${this.least()} are already printed.`
        : 'Enter 1 or more.';
    }

    return null;
  });

  protected readonly feedback = new SubmitFeedback({
    validate: () => {
      const message = this.mistake();
      return message ? [{ field: 'copies', message }] : [];
    },
    submit: () => this.done(),
  });

  private done(): void {
    const copies = this.copies();

    if (copies !== null && this.mistake() === null) {
      this.chosen.emit(copies);
    }
  }
}
