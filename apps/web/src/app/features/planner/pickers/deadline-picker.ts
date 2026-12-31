import { Component, computed, input, linkedSignal, output } from '@angular/core';

import { formatTime } from '../../../core/format/instant';
import {
  DateField,
  RadioField,
  TimeField,
  injectLocalNow,
  SubmitFeedback,
  SubmitFeedbackDirective,
  SubmitFieldDirective,
  SubmitSummary,
} from '../../../shared/ui/forms';
import { localMoment } from '../../../shared/ui/forms/values/local-time';
import { momentInstant } from '../../../shared/prints/result-form/print-times';

export interface Deadline {
  at: string;
  whenLate: 'tell' | 'plan_anyway';
}

/** The deadline of a project (board K54.6). Saves nothing. */
@Component({
  selector: 'app-deadline-picker',
  imports: [
    SubmitFeedbackDirective,
    SubmitFieldDirective,
    SubmitSummary,
    DateField,
    RadioField,
    TimeField,
  ],
  template: `
    <form class="col g12" [appSubmitFeedback]="feedback">
      <div class="grid grid-cols-[repeat(auto-fit,minmax(150px,1fr))] gap-3">
        <app-date-field
          appSubmitField="day"
          label="Day"
          short
          [(value)]="day"
          [earliest]="now().day"
        />

        <app-time-field appSubmitField="time" label="Time" [(value)]="time" />
      </div>

      <app-radio-field label="If it can’t be met" [choices]="lateChoices" [(value)]="whenLate" />

      <app-submit-summary [feedback]="feedback" />

      <div class="row g8 wrap">
        <button type="submit" class="btn pri">Set deadline</button>

        @if (value() !== null) {
          <button type="button" class="btn" (click)="chosen.emit(null)">No deadline</button>
        }

        <button type="button" class="btn" (click)="cancelled.emit()">Cancel</button>
      </div>
    </form>
  `,
})
export class DeadlinePicker {
  /** Null: no deadline. */
  readonly value = input.required<Deadline | null>();

  readonly chosen = output<Deadline | null>();

  readonly cancelled = output<void>();

  protected readonly now = injectLocalNow();

  protected readonly lateChoices = [
    { value: 'plan_anyway' as const, text: 'Plan it anyway' },
    { value: 'tell' as const, text: 'Tell me, don’t plan' },
  ];

  private readonly stored = computed(() => {
    const at = this.value()?.at;

    return at ? localMoment(Date.parse(at)) : null;
  });

  protected readonly day = linkedSignal<string | null>(() => this.stored()?.day ?? null);

  protected readonly time = linkedSignal<string | null>(() => {
    const at = this.value()?.at;

    return at ? (formatTime(at)?.slice(0, 5) ?? null) : null;
  });

  protected readonly whenLate = linkedSignal<Deadline['whenLate'] | null>(
    () => this.value()?.whenLate ?? 'plan_anyway',
  );

  /** For the host's closing question. */
  readonly isChanged = computed(() => {
    const value = this.value();
    const stored = this.stored();

    return (
      this.day() !== (stored?.day ?? null) ||
      this.time() !== (stored?.time ?? null) ||
      this.whenLate() !== (value?.whenLate ?? 'plan_anyway')
    );
  });

  protected readonly mistake = computed(() => {
    const day = this.day();
    const time = this.time();

    if (!day || !time) {
      return 'Enter a day and a time.';
    }

    const at = momentInstant({ day, time });

    if (at === null) {
      return 'That time doesn’t exist on that day. Pick another.';
    }

    const { day: today, time: timeNow } = this.now();

    return `${day} ${time}` <= `${today} ${timeNow}` ? 'Pick a moment after now.' : null;
  });

  protected readonly feedback = new SubmitFeedback({
    validate: () => {
      const issues = [];
      if (!this.day()) {
        issues.push({ field: 'day', message: 'Enter a day.' });
      }
      if (!this.time()) {
        issues.push({ field: 'time', message: 'Enter a time.' });
      }
      if (!issues.length && this.mistake()) {
        issues.push({ field: 'time', message: this.mistake()! });
      }
      return issues;
    },
    submit: () => this.done(),
  });

  private done(): void {
    const at = momentInstant({ day: this.day(), time: this.time() });

    if (at && this.mistake() === null) {
      this.chosen.emit({ at, whenLate: this.whenLate() ?? 'plan_anyway' });
    }
  }
}
