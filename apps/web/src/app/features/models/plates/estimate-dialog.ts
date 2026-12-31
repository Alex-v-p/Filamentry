/** "Enter estimate" and "Change estimate" for one plate (M70.14, G6.7). The figures are the owner's. */
import { Component, afterNextRender, computed, inject, signal, viewChild } from '@angular/core';
import { Router } from '@angular/router';

import { ApiClient } from '../../../core/api/api-client';
import type { components } from '../../../core/api/generated/api';
import type { ApiProblem } from '../../../core/api/problem';
import { keptProblem, type KeptSave } from '../../../core/saves/kept-save';
import { PendingSaves } from '../../../core/saves/pending-saves';
import type { TrackedSave } from '../../../core/saves/tracked-save';
import { EstimateForm } from '../../../shared/estimate/estimate-form';
import type { EstimatePlate } from '../../../shared/estimate/estimate-values';
import { Button } from '../../../shared/ui/button/button';
import {
  SubmitFeedback,
  SubmitFeedbackDirective,
  SubmitFieldDirective,
  SubmitSummary,
} from '../../../shared/ui/forms';
import { DurationField } from '../../../shared/ui/forms/fields/duration-field';
import {
  SurfaceFrame,
  SurfaceMain,
  SurfaceOther,
  SurfaceProblem,
  Surfaces,
  injectSurface,
} from '../../../shared/ui/surface';
import { Toasts } from '../../../shared/ui/toast';

type TypedEstimate = components['schemas']['TypedEstimateIn'] &
  Pick<components['schemas']['ManualEstimateIn'], 'total_grams'>;

interface Data {
  plate: EstimatePlate;

  addTime?: boolean;

  keepGrams?: boolean;

  emptyGramsNote?: string;

  /** Existing figures for this plate, or empty when starting from nothing. */
  typed: TypedEstimate[];

  saved: () => void;
}

@Component({
  selector: 'app-estimate-dialog',
  imports: [
    Button,
    DurationField,
    EstimateForm,
    SubmitFeedbackDirective,
    SubmitFieldDirective,
    SubmitSummary,
    SurfaceFrame,
    SurfaceMain,
    SurfaceOther,
  ],
  template: `
    <app-surface-frame [appSubmitFeedback]="feedback" [unsaved]="unsaved()" [problem]="problem()">
      <fieldset class="m-0 min-w-0 border-0 p-0" [disabled]="!!attempt()">
        @if (keepGrams) {
          <app-duration-field
            appSubmitField="duration_s"
            label="Print time"
            [(value)]="printTime"
            (input)="timeTouched.set(true)"
          />
          <p class="s m mt-2">The existing grams stay the same.</p>
        } @else {
          @if (surface.data.emptyGramsNote; as note) {
            <p class="s m mb-2">{{ note }}</p>
          }
          <app-estimate-form [plates]="plates" [typed]="typed" />
        }
      </fieldset>

      <app-submit-summary surfaceNote [feedback]="feedback" />

      <button surfaceOther appButton (click)="surface.requestClose()">
        {{ attempt()?.isWaiting() ? 'Close' : 'Cancel' }}
      </button>

      <button
        surfaceMain
        appButton
        kind="primary"
        busyText="Saving"
        [saving]="!!attempt() && !attempt()?.isWaiting()"
        (click)="feedback.submit()"
      >
        {{ attempt()?.isWaiting() ? 'Check again' : 'Save figures' }}
      </button>
    </app-surface-frame>
  `,
})
class EstimateDialog {
  protected readonly surface = injectSurface<Data>();

  protected readonly plates = [this.surface.data.plate];

  private readonly api = inject(ApiClient);

  private readonly pending = inject(PendingSaves);

  private readonly surfaces = inject(Surfaces);

  private readonly router = inject(Router);

  private readonly toasts = inject(Toasts);

  private readonly form = viewChild(EstimateForm);

  private readonly id = `plate-estimate-${this.surface.data.plate.key}`;

  private readonly kept = this.pending.take<Data['typed'], unknown>(this.id);

  protected readonly typed = this.kept?.contents ?? this.surface.data.typed;

  protected readonly keepGrams = !!this.surface.data.keepGrams;

  protected readonly printTime = signal(this.typed[0]?.duration_s ?? null);

  protected readonly timeTouched = signal(false);

  private readonly timeChanged = computed(
    () => this.printTime() !== (this.typed[0]?.duration_s ?? null),
  );

  protected readonly attempt = signal<TrackedSave<unknown> | null>(null);

  protected readonly feedback = new SubmitFeedback({
    validate: () => {
      if (!this.keepGrams) {
        return this.form()?.requiredIssues() ?? [{ message: 'Wait for the plate to load.' }];
      }

      return this.printTime() === null
        ? [{ field: 'duration_s', message: 'Enter a print time.' }]
        : [];
    },
    submit: () => this.save(),
    unchanged: () => !this.kept && !this.timeChanged() && !this.form()?.isChanged(),
    finish: () => this.surface.close(),
  });

  private readonly refusal = signal<SurfaceProblem | null>(
    this.kept?.problem
      ? { title: 'The figures aren’t saved.', text: this.kept.problem.detail }
      : null,
  );

  protected readonly problem = computed<SurfaceProblem | null>(() =>
    this.attempt()?.isWaiting()
      ? { title: 'No answer. It may have worked.', tone: 'no-answer' }
      : this.refusal(),
  );

  // The frame asks before the form has its plates, and reading them then stops the drawing.
  private readonly isDrawn = signal(false);

  protected readonly unsaved = computed(() =>
    this.isDrawn() &&
    !this.attempt() &&
    (this.kept || this.timeTouched() || this.timeChanged() || this.form()?.isChanged())
      ? 'You haven’t saved these figures.'
      : null,
  );

  constructor() {
    afterNextRender(() => this.isDrawn.set(true));

    if (this.kept?.save) {
      this.follow(this.kept.save, this.typed);
    } else if (this.kept) {
      this.pending.forgetOverReload(this.id);
    }
  }

  protected save(): void {
    const attempt = this.attempt();

    if (attempt) {
      if (attempt.isWaiting()) {
        void this.pending.lookUp(attempt);
      }

      return;
    }

    const printTime = this.printTime();

    const typed: TypedEstimate[] | null = this.keepGrams
      ? [{ ...this.typed[0], duration_s: printTime }]
      : (this.form()?.read() ?? null);

    if (typed === null) {
      return;
    }

    const estimate = typed[0];
    const body: components['schemas']['ManualEstimateIn'] = {
      channels: estimate.channels ?? [],
      duration_s: estimate.duration_s,
      not_used: estimate.not_used ?? [],
      grams_include_waste: estimate.grams_include_waste,
      ...(this.keepGrams && { total_grams: estimate.total_grams }),
    };

    const save = this.pending.start<unknown>({
      send: (idempotencyKey) =>
        this.api.post('/api/v1/imports/plates/{plate_id}/estimates', {
          path: { plate_id: this.surface.data.plate.key },
          body,
          idempotencyKey,
        }),
    });

    this.refusal.set(null);
    this.follow(save, typed);
    this.surface.setSaving(true);
    void save.send().then(() => this.surface.setSaving(false));
  }

  private follow(save: TrackedSave<unknown>, typed: Data['typed']): void {
    const { plate } = this.surface.data;
    const kept: KeptSave = {
      id: this.id,
      key: save.key,
      name: `the estimate for ${plate.title}`,
      title: plate.title,
      about: 'Estimate',
      doing: `saving the estimate for ${plate.title}`,
      savedText: 'Figures saved',
      address: this.router.url,
      contents: typed,
      problem: null,
    };

    this.attempt.set(save);
    this.pending.keepOverReload(kept);

    const saved = () => {
      this.toasts.success('Figures saved');
      this.surface.data.saved();
    };
    const keep = (problem: ApiProblem | null) => {
      this.pending.keep({
        id: this.id,
        name: kept.name,
        title: kept.title,
        about: kept.about,
        contents: typed,
        save: problem ? null : save,
        problem,
        kept: problem ? { ...kept, problem: keptProblem(problem) } : kept,
        reopen: () => openEstimate(this.surfaces, this.surface.data, this.surface.origin!),
        saved,
        released: () => undefined,
      });
    };
    let keptOnClose = false;

    void this.surface.closed.then(() => {
      if (!save.hasEnded && !save.isForgotten) {
        keptOnClose = true;
        keep(null);
      }
    });

    void save.ended.then((end) => {
      this.attempt.set(null);

      if (end.kind === 'refused' || end.kind === 'closed') {
        if (this.surface.isOpen()) {
          this.pending.forgetOverReload(this.id);
          this.feedback.refuse(end.problem);
          this.feedback.present(false);
        } else if (!keptOnClose) {
          keep(end.problem);
        }

        return;
      }

      if (!keptOnClose) {
        this.pending.forgetOverReload(this.id);
        this.surface.close();
        saved();
      }
    });
  }
}

export function openEstimate(surfaces: Surfaces, data: Data, origin: HTMLElement): void {
  surfaces.open<EstimateDialog, Data>(EstimateDialog, {
    kind: 'drawer',
    title: data.addTime
      ? 'Add print time'
      : data.typed.length > 0
        ? 'Change estimate'
        : 'Enter estimate',
    origin,
    data,
  });
}
