/** Board G48.10: some of the selected models can't be archived now; the others can. */
import { Component } from '@angular/core';
import { RouterLink } from '@angular/router';

import { SurfaceFrame, SurfaceMain, SurfaceOther, injectSurface } from '../../../shared/ui/surface';
import { plannerLinks } from '../../planner/data/planner-links';

export interface ArchiveSomeData {
  /** Those that are printing now. */
  names: readonly string[];

  /** Those that are in the accepted plan. */
  planned: readonly string[];

  archivable: number;

  archive: () => void;
}

@Component({
  selector: 'app-archive-some-dialog',
  imports: [RouterLink, SurfaceFrame, SurfaceMain, SurfaceOther],
  template: `
    <app-surface-frame>
      @for (name of data.names; track name) {
        <p>
          <b>{{ name }}</b> is printing now. Archive it when the print is done.
        </p>
      }

      @for (name of data.planned; track name) {
        <p>
          <b>{{ name }}</b> is in your plan. Take it out first.
        </p>
      }

      @if (data.planned.length > 0) {
        <p>
          <a class="link" [routerLink]="plan" (click)="surface.close()">Open the planner</a>
        </p>
      }

      <p>The other {{ data.archivable }} can be archived now.</p>

      <button surfaceOther type="button" class="btn" (click)="surface.requestClose()">
        Cancel
      </button>

      <button surfaceMain type="button" class="btn pri" (click)="archive()">
        Archive the other {{ data.archivable }}
      </button>
    </app-surface-frame>
  `,
})
export class ArchiveSomeDialog {
  protected readonly surface = injectSurface<ArchiveSomeData>();

  protected readonly data = this.surface.data;

  protected readonly plan = plannerLinks.plan;

  protected archive(): void {
    this.surface.close();
    this.data.archive();
  }
}
