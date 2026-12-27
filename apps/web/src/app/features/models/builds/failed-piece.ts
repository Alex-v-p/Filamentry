/**
 * "This one doesn't work" (Q22.6, Q22.13): good pieces of a confirmed print that turn out not to
 * work. The print's grams stay as they are.
 */
import { Component, computed, inject, input, output, signal } from '@angular/core';

import { ApiClient } from '../../../core/api/api-client';
import { randomId } from '../../../core/api/random-id';
import { formatDate } from '../../../core/format/instant';
import { Button } from '../../../shared/ui/button/button';
import { Note } from '../../../shared/ui/feedback';
import { RadioField, StepperField } from '../../../shared/ui/forms';
import { Toasts } from '../../../shared/ui/toast';
import { BuildRequest } from './build-requests';

export interface GoodPrint {
  attemptId: string;

  revisionId: string;

  good: number;

  finishedAt: string | null;
}

@Component({
  selector: 'app-failed-piece',
  imports: [Button, Note, RadioField, StepperField],
  host: { class: 'col g12' },
  template: `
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
        label="How many don’t work"
        [value]="count()"
        (valueChange)="count.set($event)"
        [least]="1"
        [most]="print().good"
      />
    }

    <p class="s m">The grams of that print stay as they are.</p>

    @if (request.problem()) {
      <app-note kind="bad" heading="Nothing was changed" [body]="request.problem()" role="alert" />
    }

    <div class="row g8 wrap">
      <button type="button" class="btn" (click)="closed.emit()">Cancel</button>

      <button appButton kind="primary" [saving]="request.busy()" (click)="mark()">
        Mark as failed
      </button>
    </div>
  `,
})
export class FailedPiece {
  private readonly api = inject(ApiClient);

  private readonly toasts = inject(Toasts);

  readonly partName = input.required<string>();

  /** Newest first; never empty. */
  readonly prints = input.required<readonly GoodPrint[]>();

  readonly closed = output<void>();

  readonly changed = output<void>();

  protected readonly picked = signal<string | null>(null);

  protected readonly count = signal<number | null>(1);

  protected readonly request = new BuildRequest();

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

  protected choose(key: string | null): void {
    this.picked.set(key);
    this.count.set(1);
  }

  protected async mark(): Promise<void> {
    const print = this.print();
    const count = print.good > 1 ? this.count() : 1;

    if (count === null || count < 1 || count > print.good) {
      return;
    }

    const body = { attempt_id: print.attemptId, revision_id: print.revisionId, count };
    const done = await this.request.send(body, (idempotencyKey) =>
      this.api.post('/api/v1/planner/pieces/failed', { body, idempotencyKey }),
    );

    if (!done) {
      return;
    }

    this.toasts.success(`${count} ${this.partName()} marked as failed`, {
      action: { label: 'Undo', run: () => this.undo(done.event_id) },
    });
    this.changed.emit();
    this.closed.emit();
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
          this.changed.emit();
        },
        error: () => this.toasts.error('That couldn’t be undone. See Activity.'),
      });
  }
}
