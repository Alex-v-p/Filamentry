/**
 * "Build another one" (Q15): a new build of the same model, which starts at 0. Pieces printed
 * before it are asked about once, with the same words as for the first build.
 */
import { Component, computed, inject, input, output, signal } from '@angular/core';
import { Router } from '@angular/router';

import { ApiClient } from '../../../core/api/api-client';
import type { components } from '../../../core/api/generated/api';
import { createResource } from '../../../core/data/resource';
import { Button } from '../../../shared/ui/button/button';
import {
  RadioField,
  StepperField,
  SubmitFeedback,
  SubmitFeedbackDirective,
  SubmitFieldDirective,
  SubmitSummary,
} from '../../../shared/ui/forms';
import { Note } from '../../../shared/ui/feedback';
import { CalculateRun } from '../../planner/add-models/calculate-run';
import { answersFor, askedPieces } from '../../planner/add-models/older-pieces';
import { plannerLinks } from '../../planner/data/planner-links';
import { type BuildRequest, whenEnded } from './build-requests';

type PartRow = components['schemas']['PartRow'];

type ModelsAdded = components['schemas']['ModelsAdded'];

@Component({
  selector: 'app-another-build',
  imports: [
    SubmitFeedbackDirective,
    SubmitFieldDirective,
    SubmitSummary,
    Button,
    CalculateRun,
    Note,
    RadioField,
    StepperField,
  ],
  host: { class: 'col g12' },
  template: `
    <div class="col g12" [appSubmitFeedback]="feedback">
      <h3 class="t3" tabindex="-1">Build another one</h3>

      @if (isAdded()) {
        <p class="s m" role="status">Added. Nothing is reserved until you accept the plan.</p>

        <app-calculate-run autoStart="first_plan" />

        <button type="button" class="btn self-start" (click)="closed.emit()">Close</button>
      } @else {
        @for (question of asked(); track question.key) {
          <app-radio-field
            [label]="question.text"
            [choices]="question.choices"
            [value]="chosen()[question.key] ?? null"
            (valueChange)="answer(question.key, $event)"
          />
        }

        <app-stepper-field
          appSubmitField="sets"
          submitTarget="input"
          label="How many sets"
          [value]="sets()"
          (valueChange)="sets.set($event)"
          [least]="1"
          [most]="99"
        />

        @if (request().problem(); as problem) {
          <app-note kind="bad" [heading]="problem.heading" [body]="problem.body" role="alert" />
        }

        <app-submit-summary [feedback]="feedback" />

        <div class="row g8 wrap">
          <button type="button" class="btn" (click)="closed.emit()">Cancel</button>

          <button appButton kind="primary" [saving]="request().busy()" (click)="feedback.submit()">
            Plan it
          </button>
        </div>
      }
    </div>
  `,
})
export class AnotherBuild {
  private readonly api = inject(ApiClient);

  private readonly router = inject(Router);

  readonly modelId = input.required<string>();

  readonly parts = input.required<readonly PartRow[]>();

  readonly request = input.required<BuildRequest<unknown, ModelsAdded>>();

  readonly closed = output<void>();

  readonly changed = output<void>();

  protected readonly sets = signal<number | null>(1);

  protected readonly chosen = signal<Record<string, boolean>>({});

  protected readonly isAdded = signal(false);

  /** Optional parts are left out, as when a plan is first made; a part without a file can't print. */
  private readonly printable = computed(() => this.parts().filter((part) => part.in_use !== null));

  private readonly included = computed(() =>
    this.printable()
      .filter((part) => part.kind !== 'optional')
      .map((part) => part.id),
  );

  private readonly pieces = createResource({
    params: () => {
      const sets = this.sets();

      return sets && this.included().length > 0
        ? { id: this.modelId(), sets, part: this.included() }
        : undefined;
    },
    load: ({ id, sets, part }) =>
      this.api.get('/api/v1/planner/models/{model_id}/printed-before', {
        path: { model_id: id },
        query: { sets, part, is_another_one: true },
      }),
    keepPrevious: true,
  });

  protected readonly asked = computed(() => askedPieces(this.pieces.data()?.questions ?? []));

  constructor() {
    whenEnded(
      () => this.request(),
      (end) => {
        if (end.kind === 'refused') {
          // Pieces may have gone to another build meanwhile: ask with the numbers of now.
          this.chosen.set({});
          this.pieces.reload();
          return;
        }

        this.changed.emit();

        if (end.saved?.has_accepted_plan) {
          void this.router.navigateByUrl(plannerLinks.plan);
        } else {
          this.isAdded.set(true);
        }
      },
    );
  }

  protected answer(key: string, value: boolean | null): void {
    if (value !== null) {
      this.chosen.update((chosen) => ({ ...chosen, [key]: value }));
    }
  }

  protected readonly feedback = new SubmitFeedback({
    validate: () => {
      const value = this.sets();
      const limit = 99;
      return value === null || !Number.isInteger(value) || value < 1 || value > limit
        ? [{ field: 'sets', message: `Enter a whole number from 1 to ${limit}.` }]
        : [];
    },
    submit: () => this.add(),
  });

  private async add(): Promise<void> {
    const sets = this.sets();

    if (this.request().isUnanswered) {
      await this.request().checkAgain();
      return;
    }

    if (sets === null || sets < 1 || sets > 99) {
      return;
    }

    const body = {
      models: [
        {
          model_id: this.modelId(),
          sets,
          parts: this.printable().map((part) => ({
            part_id: part.id,
            is_included: this.included().includes(part.id),
          })),
          printed_before: answersFor(this.asked(), this.chosen()),
          is_another_one: true,
        },
      ],
    };
    await this.request().send(body, (idempotencyKey) =>
      this.api.post('/api/v1/planner/projects', { body, idempotencyKey }),
    );
  }
}
