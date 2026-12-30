/** "Enter when it ends" for a print without a known end (board K27.11). */
import { Component, computed, inject, signal } from '@angular/core';

import { ApiClient } from '../../../core/api/api-client';
import { momentInstant } from '../../../shared/prints/result-form/print-times';
import { Button } from '../../../shared/ui/button/button';
import {
  DateField,
  TimeField,
  localMoment,
  SubmitFeedback,
  SubmitFeedbackDirective,
  SubmitFieldDirective,
  SubmitSummary,
} from '../../../shared/ui/forms';
import { SurfaceFrame, SurfaceMain, SurfaceOther, injectSurface } from '../../../shared/ui/surface';
import { Toasts } from '../../../shared/ui/toast';
import { ProjectChanges } from '../data/project-changes';
import { injectSourceNow } from '../plates/source-now';
import { createDialogSave } from './dialog-save';

export interface PrintEndsData {
  attemptId: string;
}

@Component({
  selector: 'app-planner-print-ends-dialog',
  imports: [
    Button,
    SubmitFeedbackDirective,
    SubmitFieldDirective,
    SubmitSummary,
    DateField,
    SurfaceFrame,
    SurfaceMain,
    SurfaceOther,
    TimeField,
  ],
  template: `
    <app-surface-frame
      [appSubmitFeedback]="feedback"
      [problem]="save.problem()"
      [unsaved]="day() || time() ? 'You haven’t saved this end time.' : null"
    >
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

      <button appButton surfaceOther (click)="surface.requestClose()">Cancel</button>

      <span surfaceMain class="contents">
        @if (save.unanswered()) {
          <button appButton kind="primary" (click)="save.checkAgain()">Check again</button>
        } @else {
          <button appButton kind="primary" [saving]="surface.saving()" (click)="feedback.submit()">
            Save
          </button>
        }
      </span>
      <app-submit-summary surfaceNote [feedback]="feedback" />
    </app-surface-frame>
  `,
})
export class PrintEndsDialog {
  protected readonly surface = injectSurface<PrintEndsData>();

  private readonly api = inject(ApiClient);

  private readonly changes = inject(ProjectChanges);

  private readonly toasts = inject(Toasts);

  protected readonly save = createDialogSave();

  private readonly sourceNow = injectSourceNow();

  /** By the clock of the printer source (D5, "One clock per source"). */
  protected readonly now = computed(() => localMoment(this.sourceNow()));

  protected readonly day = signal<string | null>(null);

  protected readonly time = signal<string | null>(null);

  protected readonly mistake = computed(() => {
    if (!momentInstant({ day: this.day(), time: this.time() })) {
      return 'Enter a day and a time.';
    }

    return `${this.day()} ${this.time()}` <= `${this.now().day} ${this.now().time}`
      ? 'Pick a moment after now.'
      : null;
  });

  protected readonly feedback = new SubmitFeedback({
    validate: () => {
      const message = this.mistake();
      return message ? [{ field: this.day() ? 'time' : 'day', message }] : [];
    },
    noAnswer: this.save.unanswered,
    checkAgain: this.save.checkAgain,
    submit: () => this.submit(),
  });

  private async submit(): Promise<void> {
    const endsAt = momentInstant({ day: this.day(), time: this.time() });

    if (!endsAt || this.mistake() !== null) {
      return;
    }

    await this.save.run({
      refused: 'Nothing was saved',
      refusedLater: 'The end of the print isn’t saved.',
      send: (idempotencyKey) =>
        this.api.post('/api/v1/planner/prints/{attempt_id}/ends', {
          path: { attempt_id: this.surface.data.attemptId },
          body: { ends_at: endsAt },
          idempotencyKey,
        }),
      done: () => {
        this.changes.changed();
        this.toasts.success('End time saved');
      },
    });
  }
}
