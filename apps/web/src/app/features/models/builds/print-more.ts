/**
 * "Print more of this part" (Q12, Q31): a plate that holds it is added to the next plan once more.
 * Nothing changes until that plan is accepted.
 */
import { Component, computed, inject, input, output, signal } from '@angular/core';
import { firstValueFrom, map } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import { ApiProblem } from '../../../core/api/problem';
import { createResource } from '../../../core/data/resource';
import { withAnswerLimit } from '../../../core/saves/answer-limit';
import { Button } from '../../../shared/ui/button/button';
import { LoadContent, LoadState, Note } from '../../../shared/ui/feedback';
import {
  RadioField,
  StepperField,
  SubmitFeedback,
  SubmitFeedbackDirective,
  SubmitFieldDirective,
  SubmitSummary,
} from '../../../shared/ui/forms';
import { CalculateRun } from '../../planner/add-models/calculate-run';
import { againKey, draftWishes } from '../../planner/menus/draft-wishes';
import { type BuildRequest, whenEnded } from './build-requests';
import { plateText, platesWith } from './build-words';

@Component({
  selector: 'app-print-more',
  imports: [
    SubmitFeedbackDirective,
    SubmitFieldDirective,
    SubmitSummary,
    Button,
    CalculateRun,
    LoadContent,
    LoadState,
    Note,
    RadioField,
    StepperField,
  ],
  host: { class: 'col g12' },
  template: `
    <div class="col g12" [appSubmitFeedback]="feedback">
      <h3 class="t3" tabindex="-1">Print more: {{ partName() }}</h3>

      @if (isAdded()) {
        <p class="s m" role="status">Added. Nothing changes until you accept the new plan.</p>

        <app-calculate-run autoStart="print_again" />

        <button type="button" class="btn self-start" (click)="closed.emit()">Close</button>
      } @else {
        <app-load-state
          [resource]="edit"
          variant="part"
          failedTitle="The plates didn’t load"
          safeText="Nothing is added."
          what="Loading the plates"
        >
          <ng-template appLoadContent>
            @if (choices().length === 0) {
              <p class="s m">No plate of this build holds this part.</p>
            } @else {
              <div class="col g12">
                <app-radio-field
                  label="Which plate"
                  [choices]="choices()"
                  [value]="chosen()"
                  (valueChange)="picked.set($event)"
                />

                <app-stepper-field
                  appSubmitField="times"
                  submitTarget="input"
                  label="How many times"
                  [value]="times()"
                  (valueChange)="times.set($event)"
                  [least]="1"
                  [most]="99"
                />
              </div>
            }
          </ng-template>
        </app-load-state>

        @if (request().problem(); as problem) {
          <app-note kind="bad" [heading]="problem.heading" [body]="problem.body" role="alert" />
        }

        <app-submit-summary [feedback]="feedback" />

        <div class="row g8 wrap">
          <button type="button" class="btn" (click)="closed.emit()">Cancel</button>

          @if (choices().length > 0) {
            <button
              appButton
              kind="primary"
              [saving]="request().busy() || isReading()"
              (click)="feedback.submit()"
            >
              Add to the next plan
            </button>
          }
        </div>
      }
    </div>
  `,
})
export class PrintMore {
  private readonly api = inject(ApiClient);

  readonly projectId = input.required<string>();

  readonly partName = input.required<string>();

  readonly request = input.required<BuildRequest>();

  readonly closed = output<void>();

  protected readonly times = signal<number | null>(1);

  protected readonly picked = signal<string | null>(null);

  protected readonly isAdded = signal(false);

  protected readonly isReading = signal(false);

  protected readonly edit = createResource({
    params: () => this.projectId(),
    load: (projectId) =>
      this.api
        .get('/api/v1/planner/edit')
        .pipe(
          map(
            (view) =>
              view.projects.find((project) => project.project_id === projectId)?.plates ?? [],
          ),
        ),
  });

  protected readonly choices = computed(() =>
    platesWith(this.edit.data() ?? [], this.partName()).map((plate) => ({
      value: plate.plate_id,
      text: plateText(plate, this.partName()),
    })),
  );

  /** Only a plate that is offered for this part is ever sent. */
  protected readonly chosen = computed(() => {
    const picked = this.choices().find((choice) => choice.value === this.picked());

    return (picked ?? this.choices()[0])?.value ?? null;
  });

  constructor() {
    whenEnded(
      () => this.request(),
      (end) => {
        if (end.kind === 'done') {
          this.isAdded.set(true);
        }
      },
    );
  }

  protected readonly feedback = new SubmitFeedback({
    validate: () => {
      const value = this.times();
      const limit = 99;
      return value === null || !Number.isInteger(value) || value < 1 || value > limit
        ? [{ field: 'times', message: `Enter a whole number from 1 to ${limit}.` }]
        : [];
    },
    submit: () => this.add(),
  });

  private async add(): Promise<void> {
    const request = this.request();
    const plateId = this.chosen();
    const times = this.times();
    const projectId = this.projectId();

    if (request.isUnanswered) {
      await request.checkAgain();
      return;
    }

    if (!plateId || times === null || times < 1 || times > 99 || this.isReading()) {
      return;
    }

    const total = await this.newTotal(projectId, plateId, times);

    if (total === null) {
      return;
    }

    const body = {
      changes: [
        { kind: 'print_again' as const, project_id: projectId, plate_id: plateId, times: total },
      ],
    };

    await request.send(body, (idempotencyKey) =>
      this.api.patch('/api/v1/planner/draft', { body, idempotencyKey }),
    );
  }

  /** The draft holds one total per plate, so what is in it already is added to. */
  private async newTotal(
    projectId: string,
    plateId: string,
    times: number,
  ): Promise<number | null> {
    this.isReading.set(true);

    try {
      const draft = await firstValueFrom(withAnswerLimit(this.api.get('/api/v1/planner/draft')));
      const before = draftWishes(draft).again.get(againKey(projectId, plateId)) ?? 0;

      if (before + times > 99) {
        const message =
          before === 99
            ? 'The draft already has 99 copies. Change it in What to print.'
            : `The draft already has ${before} copies. Add up to ${99 - before} more.`;
        this.feedback.refuse(
          new ApiProblem({
            kind: 'problem',
            status: 422,
            code: 'too_many_copies',
            detail: message,
            fieldErrors: [{ field: 'times', message }],
          }),
        );
        return null;
      }

      return before + times;
    } catch (error: unknown) {
      this.request().refuse(ApiProblem.from(error).detail);

      return null;
    } finally {
      this.isReading.set(false);
    }
  }
}
