import { Component, computed, input, linkedSignal, output } from '@angular/core';

import {
  CheckGroupField,
  type Choice,
  SubmitFeedback,
  SubmitFeedbackDirective,
  SubmitSummary,
} from '../../../shared/ui/forms';

/** Which plates wait for the fit check of this one (board K26.14). Saves nothing. */
@Component({
  selector: 'app-fit-check-picker',
  imports: [SubmitFeedbackDirective, SubmitSummary, CheckGroupField],
  template: `
    <form class="col g12" [appSubmitFeedback]="feedback">
      @if (plates().length > 0) {
        <app-check-group-field
          label="These wait for this fit check"
          [choices]="choices()"
          [(value)]="ticked"
        />
      } @else {
        <p class="m">No other plate can wait for this one.</p>
      }

      <app-submit-summary [feedback]="feedback" />

      <div class="row g8 wrap">
        <button type="submit" class="btn pri">Done</button>

        <button type="button" class="btn" (click)="cancelled.emit()">Cancel</button>
      </div>
    </form>
  `,
})
export class FitCheckPicker {
  readonly plates = input.required<readonly { runId: string; name: string }[]>();

  readonly waiting = input.required<readonly string[]>();

  readonly chosen = output<string[]>();

  readonly cancelled = output<void>();

  protected readonly choices = computed<Choice<string>[]>(() =>
    this.plates().map((plate) => ({ value: plate.runId, text: plate.name })),
  );

  protected readonly ticked = linkedSignal<readonly string[]>(() => this.waiting());

  /** For the host's closing question. */
  readonly isChanged = computed(
    () => [...this.ticked()].sort().join() !== [...this.waiting()].sort().join(),
  );

  protected readonly feedback = new SubmitFeedback({
    submit: () => this.done(),
  });

  private done(): void {
    this.chosen.emit([...this.ticked()]);
  }
}
