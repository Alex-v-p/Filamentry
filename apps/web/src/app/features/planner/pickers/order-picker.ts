import { Component, computed, input, linkedSignal, output } from '@angular/core';

import {
  RadioField,
  type Choice,
  SubmitFeedback,
  SubmitFeedbackDirective,
  SubmitSummary,
} from '../../../shared/ui/forms';

export interface Place {
  place: number;
  label: string;
  /** Why it can't be chosen, such as "Third rail pair is pinned here"; null when it can. */
  taken: string | null;
}

const NOT_PINNED = 0;

/** The place to pin a plate to (board K26.18). Saves nothing. */
@Component({
  selector: 'app-order-picker',
  imports: [SubmitFeedbackDirective, SubmitSummary, RadioField],
  template: `
    <form class="col g12" [appSubmitFeedback]="feedback">
      <app-radio-field label="Place in the plan" [choices]="choices()" [(value)]="pick" />

      <app-submit-summary [feedback]="feedback" />

      <div class="row g8 wrap">
        <button type="submit" class="btn pri">{{ doneText() }}</button>

        <button type="button" class="btn" (click)="cancelled.emit()">Cancel</button>
      </div>
    </form>
  `,
})
export class OrderPicker {
  readonly places = input.required<readonly Place[]>();

  /** Null: not pinned. */
  readonly value = input.required<number | null>();

  readonly doneText = input('Done');

  readonly chosen = output<number | null>();

  readonly cancelled = output<void>();

  protected readonly choices = computed<Choice<number>[]>(() => [
    { value: NOT_PINNED, text: 'Not pinned' },
    ...this.places().map((place) => ({
      value: place.place,
      text: place.label,
      unavailable: place.taken ?? undefined,
    })),
  ]);

  /** 0: not pinned. A host reads it for its preview. */
  readonly pick = linkedSignal<number | null>(() => this.value() ?? NOT_PINNED);

  /** For the host's closing question. */
  readonly isChanged = computed(() => this.pick() !== (this.value() ?? NOT_PINNED));

  protected readonly feedback = new SubmitFeedback({
    submit: () => this.done(),
  });

  private done(): void {
    const pick = this.pick();

    this.chosen.emit(pick === NOT_PINNED ? null : pick);
  }
}
