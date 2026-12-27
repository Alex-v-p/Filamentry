/** Why a model can't be deleted or archived now (D1, "Archive and delete"). */
import { Component } from '@angular/core';
import { RouterLink } from '@angular/router';

import { SurfaceFrame, SurfaceMain, SurfaceOther, injectSurface } from '../../shared/ui/surface';
import { plannerLinks } from '../planner/data/planner-links';

export interface CannotDeleteData {
  reason: string;

  /** The plan or a project stands in the way: the way there is offered. */
  isPlanned: boolean;
}

/** The codes of a refusal that the planner can undo. */
export const PLANNER_REFUSALS: ReadonlySet<string> = new Set(['planned', 'open_project']);

@Component({
  selector: 'app-cannot-delete',
  imports: [RouterLink, SurfaceFrame, SurfaceMain, SurfaceOther],
  template: `
    <app-surface-frame>
      <p>{{ surface.data.reason }}</p>

      @if (surface.data.isPlanned) {
        <a surfaceOther class="btn" [routerLink]="plan" (click)="surface.close()">
          Open the planner
        </a>
      }

      <button surfaceMain type="button" class="btn pri" (click)="surface.requestClose()">
        Close
      </button>
    </app-surface-frame>
  `,
})
export class CannotDelete {
  protected readonly surface = injectSurface<CannotDeleteData>();

  protected readonly plan = plannerLinks.plan;
}
