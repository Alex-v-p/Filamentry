import { Component } from '@angular/core';

import { SurfaceFrame, SurfaceMain, SurfaceOther, injectSurface } from '../../../shared/ui/surface';

/** Leaving stops the upload that is under way (B22). */
@Component({
  selector: 'app-leave-upload-dialog',
  imports: [SurfaceFrame, SurfaceMain, SurfaceOther],
  template: `
    <app-surface-frame>
      <p>{{ surface.data }}</p>

      <button surfaceOther type="button" class="btn" (click)="surface.close(true)">
        Leave anyway
      </button>

      <button
        surfaceMain
        type="button"
        class="btn pri"
        data-surface-focus
        (click)="surface.requestClose()"
      >
        Stay here
      </button>
    </app-surface-frame>
  `,
})
export class LeaveUploadDialog {
  protected readonly surface = injectSurface<string, boolean>();
}
