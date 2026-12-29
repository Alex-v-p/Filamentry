/** "It's one of my plates" (board K27.14): which plate a print outside the plan is. */
import { Component, computed, inject, signal } from '@angular/core';

import { ApiClient } from '../../../core/api/api-client';
import { createResource } from '../../../core/data/resource';
import { Button } from '../../../shared/ui/button/button';
import {
  RadioField,
  SubmitFeedback,
  SubmitFeedbackDirective,
  SubmitFieldDirective,
  SubmitSummary,
} from '../../../shared/ui/forms';
import { SurfaceFrame, SurfaceMain, SurfaceOther, injectSurface } from '../../../shared/ui/surface';
import { Toasts } from '../../../shared/ui/toast';
import { ProjectChanges } from '../data/project-changes';
import { plateName } from '../plates/plate-row';
import { createDialogSave } from './dialog-save';

export interface LinkPrintData {
  attemptId: string;
}

const ALL_ROWS = 200;

@Component({
  selector: 'app-planner-link-print-dialog',
  imports: [
    Button,
    SubmitFeedbackDirective,
    SubmitFieldDirective,
    SubmitSummary,
    RadioField,
    SurfaceFrame,
    SurfaceMain,
    SurfaceOther,
  ],
  template: `
    <app-surface-frame
      [appSubmitFeedback]="feedback"
      [problem]="save.problem()"
      [unsaved]="picked() ? 'You haven’t saved which plate this is.' : null"
    >
      @if (plates.data()) {
        @if (choices().length > 0) {
          <app-radio-field
            appSubmitField="run_id"
            label="Which plate is it?"
            [choices]="choices()"
            [(value)]="picked"
          />
        } @else {
          <p>No plate is left to print.</p>
        }
      } @else if (plates.status() === 'failed') {
        <p role="alert">The plates didn’t load.</p>
      } @else {
        <p class="m" role="status">Loading the plates</p>
      }

      @if (plates.data()) {
        <button appButton surfaceOther (click)="surface.requestClose()">Cancel</button>
      }

      @if (plates.data()) {
        <span surfaceMain class="contents">
          @if (save.unanswered()) {
            <button appButton kind="primary" (click)="save.checkAgain()">Check again</button>
          } @else if (choices().length > 0) {
            <button
              appButton
              kind="primary"
              [saving]="surface.saving()"
              (click)="feedback.submit()"
            >
              Save
            </button>
          }
        </span>
      }

      @if (plates.status() === 'failed') {
        <button appButton surfaceOther (click)="plates.reload()">Try again</button>
      }
      <app-submit-summary surfaceNote [feedback]="feedback" />
    </app-surface-frame>
  `,
})
export class LinkPrintDialog {
  protected readonly surface = injectSurface<LinkPrintData>();

  private readonly api = inject(ApiClient);

  private readonly changes = inject(ProjectChanges);

  private readonly toasts = inject(Toasts);

  protected readonly save = createDialogSave();

  protected readonly plates = createResource({
    params: () => true,
    load: () =>
      this.api.get('/api/v1/planner/plates', { query: { filter: 'to_print', limit: ALL_ROWS } }),
  });

  /** The next one first; the server sorts in the order of the plan. */
  protected readonly choices = computed(() =>
    (this.plates.data()?.items ?? []).map((row) => ({
      value: row.plate.run_id,
      text: plateName(row.plate),
    })),
  );

  protected readonly picked = signal<string | null>(null);

  protected readonly mistake = computed(() => (!this.picked() ? 'Choose a plate.' : null));

  protected readonly feedback = new SubmitFeedback({
    validate: () => {
      const message = this.mistake();
      return message ? [{ field: 'run_id', message }] : [];
    },
    noAnswer: this.save.unanswered,
    checkAgain: this.save.checkAgain,
    submit: () => this.submit(),
  });

  private async submit(): Promise<void> {
    const runId = this.picked();

    if (!runId) {
      return;
    }

    await this.save.run({
      refused: 'Nothing was saved',
      refusedLater: 'The print isn’t linked.',
      send: (idempotencyKey) =>
        this.api.post('/api/v1/planner/prints/{attempt_id}/link', {
          path: { attempt_id: this.surface.data.attemptId },
          body: { run_id: runId },
          idempotencyKey,
        }),
      done: () => {
        this.changes.changed();
        this.toasts.success('The print is linked to its plate');
      },
    });
  }
}
