/** "Enter an estimate" for a plate that has none (boards K27.9 and K27.10). */
import { Component, computed, inject, viewChild } from '@angular/core';

import { ApiClient } from '../../../core/api/api-client';
import { createResource } from '../../../core/data/resource';
import { Button } from '../../../shared/ui/button/button';
import { SurfaceFrame, SurfaceMain, SurfaceOther, injectSurface } from '../../../shared/ui/surface';
import { Toasts } from '../../../shared/ui/toast';
import { ProjectChanges } from '../data/project-changes';
import { createDialogSave } from '../marks/dialog-save';
import { FigureFields } from './figure-fields';
import { sendFigures, type FigureLine } from './plate-figures';

export interface EnterFiguresData {
  plateId: string;
  /** "03 Rails" */
  name: string;
}

@Component({
  selector: 'app-planner-enter-figures-dialog',
  imports: [Button, FigureFields, SurfaceFrame, SurfaceMain, SurfaceOther],
  template: `
    <app-surface-frame
      [problem]="save.problem()"
      [unsaved]="fields()?.isChanged() ? 'You haven’t saved these figures.' : null"
    >
      <p>{{ surface.data.name }}</p>

      @if (plate.data()) {
        <p class="s m">OrcaSlicer shows both after slicing. They are marked as entered by you.</p>

        <app-planner-figure-fields [lines]="lines()" />
      } @else if (plate.status() === 'failed') {
        <p role="alert">The plate didn’t load.</p>
      } @else {
        <p class="m" role="status">Loading the plate</p>
      }

      <button appButton surfaceOther (click)="surface.requestClose()">Cancel</button>

      <span surfaceMain class="contents">
        @if (plate.status() === 'failed') {
          <button appButton (click)="plate.reload()">Try again</button>
        } @else if (save.unanswered()) {
          <button appButton kind="primary" (click)="save.checkAgain()">Check again</button>
        } @else if (plate.data()) {
          <button appButton kind="primary" [saving]="surface.saving()" (click)="submit()">
            Save figures
          </button>
        }
      </span>
    </app-surface-frame>
  `,
})
export class EnterFiguresDialog {
  protected readonly surface = injectSurface<EnterFiguresData>();

  private readonly api = inject(ApiClient);

  private readonly changes = inject(ProjectChanges);

  private readonly toasts = inject(Toasts);

  protected readonly save = createDialogSave();

  protected readonly fields = viewChild(FigureFields);

  protected readonly plate = createResource({
    params: () => this.surface.data.plateId,
    load: (plateId) =>
      this.api.get('/api/v1/imports/plates/{plate_id}', { path: { plate_id: plateId } }),
  });

  /** A plate of which nothing is known has one filament, without a name. */
  protected readonly lines = computed<FigureLine[]>(() => {
    const known = this.plate.data()?.channels ?? [];

    return known.length > 0
      ? known.map(({ channel, material, colour_name }) => ({ channel, material, colour_name }))
      : [{ channel: 1, material: null, colour_name: null }];
  });

  protected submit(): void {
    const typed = this.fields()?.read();

    if (!typed) {
      return;
    }

    const { plateId, name } = this.surface.data;

    void this.save.run({
      refused: 'Nothing was saved',
      refusedLater: 'The figures aren’t saved.',
      send: (idempotencyKey) =>
        sendFigures(this.api, plateId, this.lines(), typed, { isOther: false, idempotencyKey }),
      done: () => {
        this.changes.changed();
        this.toasts.success(`Figures of ${name} saved. Calculate again to plan with them.`);
      },
    });
  }
}
