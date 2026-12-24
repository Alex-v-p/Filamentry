/** Why a model can't be deleted now (D1, "Archive and delete"). */
import { Component } from '@angular/core';

import { SurfaceFrame, SurfaceMain, injectSurface } from '../../shared/ui/surface';

@Component({
  selector: 'app-cannot-delete',
  imports: [SurfaceFrame, SurfaceMain],
  template: `
    <app-surface-frame>
      <p>{{ surface.data }}</p>

      <button surfaceMain type="button" class="btn pri" (click)="surface.requestClose()">
        Close
      </button>
    </app-surface-frame>
  `,
})
export class CannotDelete {
  protected readonly surface = injectSurface<string>();
}
