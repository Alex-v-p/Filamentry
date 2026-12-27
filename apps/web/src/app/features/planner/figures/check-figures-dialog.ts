/**
 * "Check the estimate" (boards K24.42, K24.47 and K61): figures of a file that doesn't hold the
 * shape count once the owner says that the plate was sliced as it is now. Several plates come one
 * after the other.
 */
import { Component, computed, inject, signal } from '@angular/core';
import { RouterLink } from '@angular/router';

import { ApiClient } from '../../../core/api/api-client';
import { createResource } from '../../../core/data/resource';
import { Button } from '../../../shared/ui/button/button';
import { SurfaceFrame, SurfaceMain, SurfaceOther, injectSurface } from '../../../shared/ui/surface';
import { Toasts } from '../../../shared/ui/toast';
import type { PlateView } from '../data/page-types';
import { plannerLinks } from '../data/planner-links';
import { ProjectChanges } from '../data/project-changes';
import { createDialogSave } from '../marks/dialog-save';
import { plateName } from '../plates/plate-row';
import { figuresText, readFigures, type FigureSet } from './plate-figures';

export interface CheckFiguresData {
  plates: readonly PlateView[];
  /** Opens the next plate, once this dialog has closed. */
  next?: (left: readonly PlateView[]) => void;
}

@Component({
  selector: 'app-planner-check-figures-dialog',
  imports: [Button, RouterLink, SurfaceFrame, SurfaceMain, SurfaceOther],
  template: `
    <app-surface-frame [problem]="save.problem()">
      <p>{{ name }}</p>

      @if (sets.data()) {
        @if (toConfirm(); as found) {
          <p class="b">{{ text(found) }}</p>

          <p>
            The sliced file holds no shape, so Filamentry can’t see whether it was made for the
            plate as it is now.
          </p>
        } @else {
          <p>There is nothing to confirm here. The model’s page shows its files and figures.</p>
        }

        @if (modelLink) {
          <a class="link" [routerLink]="modelLink" (click)="surface.requestClose()">
            Open the model
          </a>
        }
      } @else if (sets.status() === 'failed') {
        <p role="alert">The figures didn’t load.</p>
      } @else {
        <p class="m" role="status">Loading the figures</p>
      }

      <button appButton surfaceOther (click)="surface.requestClose()">Cancel</button>

      <span surfaceMain class="contents">
        @if (sets.status() === 'failed') {
          <button appButton (click)="sets.reload()">Try again</button>
        } @else if (save.unanswered()) {
          <button appButton kind="primary" (click)="save.checkAgain()">Check again</button>
        } @else if (toConfirm(); as found) {
          <button appButton kind="primary" [saving]="surface.saving()" (click)="confirm(found)">
            I sliced it as it is now
          </button>
        }
      </span>
    </app-surface-frame>
  `,
})
export class CheckFiguresDialog {
  protected readonly surface = injectSurface<CheckFiguresData>();

  private readonly api = inject(ApiClient);

  private readonly changes = inject(ProjectChanges);

  private readonly toasts = inject(Toasts);

  protected readonly save = createDialogSave();

  private readonly plate = this.surface.data.plates[0];

  protected readonly name = plateName(this.plate);

  protected readonly modelLink = this.plate.model_id
    ? plannerLinks.model(this.plate.model_id)
    : null;

  private readonly tries = signal(0);

  protected readonly sets = createResource({
    params: () => ({ plateId: this.plate.plate_id, tries: this.tries() }),
    load: ({ plateId }) => readFigures(this.api, plateId),
  });

  /** Those of the plate's own filament go first; a question about the shape is for its model. */
  protected readonly toConfirm = computed(() => {
    const open = (this.sets.data() ?? []).filter(
      (set) => set.verdict.state === 'not_confirmed' && set.shape_not_checked && !set.asks_shape,
    );

    return open.find((set) => set.summary.for_filaments === null) ?? open[0] ?? null;
  });

  protected readonly text = figuresText;

  protected async confirm(found: FigureSet): Promise<void> {
    const { plates, next } = this.surface.data;

    await this.save.run({
      refused: 'Nothing was confirmed',
      refusedLater: 'The estimate isn’t confirmed.',
      send: (idempotencyKey) =>
        this.api.post('/api/v1/imports/figures/{estimate_id}/confirm', {
          path: { estimate_id: found.summary.estimate_id },
          body: { outcome_key: found.outcome_key, also: [] },
          idempotencyKey,
        }),
      done: () => {
        this.changes.changed();
        this.toasts.success(`The estimate of ${this.name} is confirmed`);

        if (plates.length > 1) {
          next?.(plates.slice(1));
        }
      },
    });

    // Refused because it changed meanwhile: show it as it is now.
    if (this.surface.isOpen() && this.save.problem() && !this.save.unanswered()) {
      this.tries.update((tries) => tries + 1);
    }
  }
}
