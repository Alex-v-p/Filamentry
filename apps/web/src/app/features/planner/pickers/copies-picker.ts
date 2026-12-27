import { Component, computed, input, linkedSignal, output, signal } from '@angular/core';

import { StepperField } from '../../../shared/ui/forms';

const MOST_COPIES = 99;

/** Copies of a plate, 1 to 99 (board K26.28). Saves nothing. */
@Component({
  selector: 'app-copies-picker',
  imports: [StepperField],
  template: `
    <form class="col g12" novalidate (submit)="done($event)">
      <app-stepper-field label="Copies" [(value)]="copies" [least]="least()" [most]="most" />

      @if (mistake()) {
        <p class="err-t" role="alert">{{ mistake() }}</p>
      }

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

  private readonly tried = signal(false);

  protected readonly mistake = computed(() => {
    if (!this.tried()) {
      return null;
    }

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

  protected done(event: Event): void {
    event.preventDefault();
    this.tried.set(true);

    const copies = this.copies();

    if (copies !== null && this.mistake() === null) {
      this.chosen.emit(copies);
    }
  }
}
