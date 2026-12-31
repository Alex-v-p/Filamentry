/**
 * "This one doesn't work" (Q22.6, Q22.13): good pieces of a confirmed print that turn out not to
 * work. The print's grams stay as they are.
 */
import { Component, computed, inject, input, output, signal } from '@angular/core';

import { ApiClient } from '../../../core/api/api-client';
import type { components } from '../../../core/api/generated/api';
import { randomId } from '../../../core/api/random-id';
import { formatDate } from '../../../core/format/instant';
import { Button } from '../../../shared/ui/button/button';
import { Note } from '../../../shared/ui/feedback';
import {
  RadioField,
  StepperField,
  SubmitFeedback,
  SubmitFeedbackDirective,
  SubmitFieldDirective,
  SubmitSummary,
} from '../../../shared/ui/forms';
import { Toasts } from '../../../shared/ui/toast';
import { ModelStore } from '../data/model-store';
import { type BuildRequest, whenEnded } from './build-requests';

export interface GoodPrint {
  attemptId: string;

  revisionId: string;

  good: number;

  finishedAt: string | null;
}

type PiecesChanged = components['schemas']['PiecesChanged'];

type FailedBody = components['schemas']['PiecesFailed'];

@Component({
  selector: 'app-failed-piece',
  imports: [
    SubmitFeedbackDirective,
    SubmitFieldDirective,
    SubmitSummary,
    Button,
    Note,
    RadioField,
    StepperField,
  ],
  host: { class: 'col g12' },
  template: `
    <div class="col g12" [appSubmitFeedback]="feedback">
      <h3 class="t3" tabindex="-1">This one doesn’t work: {{ partName() }}</h3>

      @if (prints().length > 1) {
        <app-radio-field
          label="Which print"
          [choices]="choices()"
          [value]="print().attemptId + print().revisionId"
          (valueChange)="choose($event)"
        />
      }

      @if (print().good > 1) {
        <app-stepper-field
          appSubmitField="count"
          submitTarget="input"
          label="How many don’t work"
          [value]="count()"
          (valueChange)="count.set($event)"
          [least]="1"
          [most]="print().good"
        />
      }

      <p class="s m">The grams of that print stay as they are.</p>

      @if (request().problem(); as problem) {
        <app-note kind="bad" [heading]="problem.heading" [body]="problem.body" role="alert" />
      }

      <app-submit-summary [feedback]="feedback" />

      <div class="row g8 wrap">
        <button type="button" class="btn" (click)="closed.emit()">Cancel</button>

        <button appButton kind="primary" [saving]="request().busy()" (click)="feedback.submit()">
          Mark as failed
        </button>
      </div>
    </div>
  `,
})
export class FailedPiece {
  private readonly api = inject(ApiClient);

  private readonly toasts = inject(Toasts);

  private readonly store = inject(ModelStore);

  /** The build that loses the pieces, also when the print gave pieces to others. */
  readonly projectId = input.required<string>();

  readonly partName = input.required<string>();

  /** Newest first; never empty. */
  readonly prints = input.required<readonly GoodPrint[]>();

  readonly request = input.required<BuildRequest<FailedBody, PiecesChanged>>();

  readonly closed = output<void>();

  protected readonly picked = signal<string | null>(null);

  protected readonly count = signal<number | null>(1);

  protected readonly print = computed(
    () =>
      this.prints().find((one) => one.attemptId + one.revisionId === this.picked()) ??
      this.prints()[0],
  );

  protected readonly choices = computed(() =>
    this.prints().map((one) => ({
      value: one.attemptId + one.revisionId,
      text: `${formatDate(one.finishedAt) ?? 'Date unknown'}, ${one.good} good`,
    })),
  );

  constructor() {
    whenEnded(
      () => this.request(),
      (end) => {
        if (end.kind === 'refused') {
          return;
        }

        const eventId = end.saved?.event_id;

        this.toasts.success(`${end.body.count} ${this.partName()} marked as failed`, {
          action: eventId ? { label: 'Undo', run: () => this.undo(eventId) } : undefined,
        });
        // Not through an output: the panel is gone by the time Undo is pressed.
        this.store.reload();
        this.closed.emit();
      },
    );
  }

  protected choose(key: string | null): void {
    this.picked.set(key);
    this.count.set(1);
  }

  protected readonly feedback = new SubmitFeedback({
    validate: () => {
      const value = this.count();
      const limit = this.print().good;
      return value === null || !Number.isInteger(value) || value < 1 || value > limit
        ? [{ field: 'count', message: `Enter a whole number from 1 to ${limit}.` }]
        : [];
    },
    submit: () => this.mark(),
  });

  private async mark(): Promise<void> {
    if (this.request().isUnanswered) {
      await this.request().checkAgain();
      return;
    }

    const print = this.print();
    const count = print.good > 1 ? this.count() : 1;

    if (count === null || count < 1 || count > print.good) {
      return;
    }

    const body = {
      attempt_id: print.attemptId,
      revision_id: print.revisionId,
      count,
      project_id: this.projectId(),
    };

    await this.request().send(body, (idempotencyKey) =>
      this.api.post('/api/v1/planner/pieces/failed', { body, idempotencyKey }),
    );
  }

  private undo(eventId: string): void {
    this.api
      .post('/api/v1/planner/undo/{event_id}', {
        path: { event_id: eventId },
        idempotencyKey: randomId(),
      })
      .subscribe({
        next: () => {
          this.toasts.success('Undone');
          this.store.reload();
        },
        error: () => this.toasts.error('That couldn’t be undone. See Activity.'),
      });
  }
}
