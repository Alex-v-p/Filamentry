/** "It's one of my plates" (board K27.14). */
import { Component, inject, signal } from '@angular/core';

import { map } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import { createResource } from '../../../core/data/resource';
import { SaveActions } from '../../../core/saves/save-actions';
import { Button } from '../../../shared/ui/button/button';
import { SurfaceFrame, SurfaceMain, SurfaceOther, injectSurface } from '../../../shared/ui/surface';
import type { AcceptedRow } from '../data/page-types';
import { plateLabel } from '../data/timeline-data';
import { ProjectChanges } from '../data/project-changes';

@Component({
  selector: 'app-link-print-dialog',
  imports: [Button, SurfaceFrame, SurfaceMain, SurfaceOther],
  template: `
    <app-surface-frame>
      @if (plates.data(); as list) {
        <fieldset class="col g4">
          <legend class="sr">Plates that aren’t printed yet</legend>

          @for (row of list; track row.plate.run_id) {
            <label class="row g12 py-1">
              <input
                type="radio"
                name="plate"
                [value]="row.plate.run_id"
                [checked]="chosen() === row.plate.run_id"
                (change)="chosen.set(row.plate.run_id)"
              />

              <span>{{ label(row) }}</span>
            </label>
          } @empty {
            <p>Every plate of the plan is printed.</p>
          }
        </fieldset>
      } @else if (plates.problem()) {
        <p role="alert">Couldn’t read your plates.</p>

        <button type="button" class="btn sm self-start" (click)="plates.reload()">Try again</button>
      } @else {
        <p class="m">Loading your plates</p>
      }

      @if (missing()) {
        <p class="s" style="color: var(--bad)" role="alert">Choose a plate.</p>
      }

      <button appButton surfaceOther data-surface-focus (click)="surface.requestClose()">
        Cancel
      </button>

      <button appButton surfaceMain kind="primary" (click)="link()">Link to this plate</button>
    </app-surface-frame>
  `,
})
export class LinkPrintDialog {
  protected readonly surface = injectSurface<{ attemptId: string }>();

  private readonly api = inject(ApiClient);

  private readonly changes = inject(ProjectChanges);

  private readonly saves = inject(SaveActions);

  protected readonly chosen = signal<string | null>(null);

  protected readonly missing = signal(false);

  protected readonly plates = createResource<true, AcceptedRow[]>({
    params: () => true,
    load: () =>
      this.api
        .get('/api/v1/planner/plates', { query: { filter: 'to_print', limit: 200 } })
        .pipe(map((page) => page.items)),
  });

  protected label(row: AcceptedRow): string {
    return plateLabel(row.plate);
  }

  protected link(): void {
    const runId = this.chosen();

    if (runId === null) {
      this.missing.set(true);
      return;
    }

    const attemptId = this.surface.data.attemptId;

    this.surface.close();

    void this.saves.run({
      doing: 'linking the print',
      notDone: 'The print isn’t linked.',
      send: (idempotencyKey) =>
        this.api.post('/api/v1/planner/prints/{attempt_id}/link', {
          path: { attempt_id: attemptId },
          body: { run_id: runId },
          idempotencyKey,
        }),
      done: () => {
        this.changes.changed();

        return { text: 'Linked to the plate' };
      },
    });
  }
}
