import { Component, computed, input, linkedSignal, output } from '@angular/core';

import {
  RadioField,
  type Choice,
  SubmitFeedback,
  SubmitFeedbackDirective,
  SubmitSummary,
} from '../../../shared/ui/forms';

export type Overnight = 'rules' | 'always' | 'never';

/** Overnight per plate (boards K26.26 and K26.27). Saves nothing. */
@Component({
  selector: 'app-overnight-picker',
  imports: [SubmitFeedbackDirective, SubmitSummary, RadioField],
  template: `
    <form class="col g12" [appSubmitFeedback]="feedback">
      <app-radio-field label="Overnight" [choices]="choices()" [(value)]="pick" />

      <app-submit-summary [feedback]="feedback" />

      <div class="row g8 wrap">
        <button type="submit" class="btn pri">Done</button>

        <button type="button" class="btn" (click)="cancelled.emit()">Cancel</button>
      </div>
    </form>
  `,
})
export class OvernightPicker {
  readonly value = input.required<Overnight>();

  /** Why "Never" can't be chosen; null when it can. */
  readonly neverReason = input<string | null>(null);

  readonly chosen = output<Overnight>();

  readonly cancelled = output<void>();

  protected readonly choices = computed<Choice<Overnight>[]>(() => [
    { value: 'rules', text: 'As in your rules' },
    { value: 'always', text: 'Always' },
    { value: 'never', text: 'Never', unavailable: this.neverReason() ?? undefined },
  ]);

  protected readonly pick = linkedSignal<Overnight | null>(() => this.value());

  /** For the host's closing question. */
  readonly isChanged = computed(() => this.pick() !== this.value());

  protected readonly feedback = new SubmitFeedback({
    submit: () => this.done(),
  });

  private done(): void {
    this.chosen.emit(this.pick() ?? this.value());
  }
}
