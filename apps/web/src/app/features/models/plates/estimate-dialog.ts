/** "Enter estimate" and "Change" for one plate (M70.14, G6.7). The figures are the owner's. */
import { Component, afterNextRender, computed, inject, signal, viewChild } from '@angular/core';

import { ApiClient } from '../../../core/api/api-client';
import type { components } from '../../../core/api/generated/api';
import { RequestKey } from '../../../core/api/idempotency';
import { ApiProblem } from '../../../core/api/problem';
import { EstimateForm } from '../../../shared/estimate/estimate-form';
import type { EstimatePlate } from '../../../shared/estimate/estimate-values';
import { Button } from '../../../shared/ui/button/button';
import {
  SurfaceFrame,
  SurfaceMain,
  SurfaceOther,
  SurfaceProblem,
  Surfaces,
  injectSurface,
} from '../../../shared/ui/surface';
import { Toasts } from '../../../shared/ui/toast';

interface Data {
  plate: EstimatePlate;

  /** The owner's own figures, to change them; empty to start from nothing. */
  typed: components['schemas']['TypedEstimateIn'][];

  saved: () => void;
}

@Component({
  selector: 'app-estimate-dialog',
  imports: [Button, EstimateForm, SurfaceFrame, SurfaceMain, SurfaceOther],
  template: `
    <app-surface-frame [unsaved]="unsaved()" [problem]="problem()">
      <app-estimate-form [plates]="plates" [typed]="typed" />

      <button surfaceOther appButton (click)="surface.requestClose()">Cancel</button>

      <button
        surfaceMain
        appButton
        kind="primary"
        busyText="Saving"
        [saving]="isSaving()"
        (click)="save()"
      >
        Save figures
      </button>
    </app-surface-frame>
  `,
})
class EstimateDialog {
  protected readonly surface = injectSurface<Data>();

  protected readonly plates = [this.surface.data.plate];

  protected readonly typed = this.surface.data.typed;

  private readonly api = inject(ApiClient);

  private readonly toasts = inject(Toasts);

  private readonly form = viewChild(EstimateForm);

  private readonly key = new RequestKey();

  protected readonly isSaving = signal(false);

  protected readonly problem = signal<SurfaceProblem | null>(null);

  // The frame asks before the form has its plates, and reading them then stops the drawing.
  private readonly isDrawn = signal(false);

  protected readonly unsaved = computed(() =>
    this.isDrawn() && this.form()?.isChanged() ? 'You haven’t saved these figures.' : null,
  );

  constructor() {
    afterNextRender(() => this.isDrawn.set(true));
  }

  protected save(): void {
    const typed = this.form()?.read() ?? null;

    if (typed === null || this.isSaving()) {
      return;
    }

    if (typed.length === 0) {
      this.problem.set({ title: 'Enter the grams of a colour or the print time.' });
      return;
    }

    const estimate = typed[0];
    const body: components['schemas']['ManualEstimateIn'] = {
      channels: estimate.channels ?? [],
      duration_s: estimate.duration_s,
      not_used: estimate.not_used ?? [],
      grams_include_waste: estimate.grams_include_waste,
    };

    this.problem.set(null);
    this.isSaving.set(true);
    this.surface.setSaving(true);
    this.api
      .post('/api/v1/imports/plates/{plate_id}/estimates', {
        path: { plate_id: this.surface.data.plate.key },
        body,
        idempotencyKey: this.key.keyFor(body),
      })
      .subscribe({
        next: () => {
          this.surface.setSaving(false);
          this.surface.close();
          this.toasts.success('Figures saved');
          this.surface.data.saved();
        },
        error: (error: unknown) => {
          const problem = ApiProblem.from(error);

          this.isSaving.set(false);
          this.surface.setSaving(false);
          this.problem.set(
            problem.isConnectionProblem
              ? { title: 'No answer. Try again.', tone: 'no-answer' }
              : { title: 'The figures aren’t saved.', text: problem.detail },
          );
        },
      });
  }
}

export function openEstimate(surfaces: Surfaces, data: Data, origin: HTMLElement): void {
  surfaces.open<EstimateDialog, Data>(EstimateDialog, {
    kind: 'drawer',
    title: data.typed.length > 0 ? 'Change' : 'Enter estimate',
    origin,
    data,
  });
}
