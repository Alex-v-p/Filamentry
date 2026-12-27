/** "Remove this plan?" (boards K27.7 and K27.31). It stops no print. */
import { Component, computed, inject, signal } from '@angular/core';

import { ApiClient } from '../../../core/api/api-client';
import type { components } from '../../../core/api/generated/api';
import { createResource } from '../../../core/data/resource';
import { SaveActions } from '../../../core/saves/save-actions';
import { Button } from '../../../shared/ui/button/button';
import { SurfaceFrame, SurfaceMain, SurfaceOther, injectSurface } from '../../../shared/ui/surface';
import { ProjectChanges } from '../data/project-changes';
import { removePlanText } from '../text/remove-plan-text';

type Preview = components['schemas']['RemovePlanPreview'];

@Component({
  selector: 'app-remove-plan-dialog',
  imports: [Button, SurfaceFrame, SurfaceMain, SurfaceOther],
  template: `
    <app-surface-frame>
      @if (preview.data()) {
        @for (sentence of sentences(); track $index) {
          <p>{{ sentence }}</p>
        }
      } @else if (preview.problem()) {
        <p role="alert">Couldn’t read what removing it does. Nothing was removed.</p>

        <button type="button" class="btn sm self-start" (click)="preview.reload()">
          Try again
        </button>
      } @else {
        <p class="m">Looking up what it frees</p>
      }

      <button appButton surfaceOther data-surface-focus (click)="surface.requestClose()">
        Keep plan
      </button>

      @if (preview.data()) {
        <button appButton surfaceMain kind="danger" (click)="remove()">Remove plan</button>
      }
    </app-surface-frame>
  `,
})
export class RemovePlanDialog {
  protected readonly surface = injectSurface<unknown>();

  private readonly api = inject(ApiClient);

  private readonly changes = inject(ProjectChanges);

  private readonly saves = inject(SaveActions);

  protected readonly preview = createResource<true, Preview>({
    params: () => true,
    load: () => this.api.get('/api/v1/planner/plan/remove'),
  });

  protected readonly sentences = computed(() => {
    const found = this.preview.data();

    return found ? removePlanText(found) : [];
  });

  protected remove(): void {
    const found = this.preview.data();

    if (!found) {
      return;
    }

    this.surface.close();

    void this.saves.run({
      doing: 'removing the plan',
      notDone: 'Nothing was removed.',
      send: (idempotencyKey) =>
        this.api.post('/api/v1/planner/plan/remove', {
          body: { plan_id: found.plan_id },
          idempotencyKey,
        }),
      done: (result) => {
        this.changes.changed();

        const freed = (result as { freed_g: string } | null)?.freed_g;

        return {
          text: freed
            ? `Plan removed, ${Math.round(Number(freed))} g is free again`
            : 'Plan removed',
        };
      },
    });
  }
}
