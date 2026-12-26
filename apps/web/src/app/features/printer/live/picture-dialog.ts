import { Component } from '@angular/core';

import { SurfaceFrame, injectSurface } from '../../../shared/ui/surface';

export interface PictureData {
  /** Reads the picture as it is now, so that the full screen stays live. */
  url: () => string | null;
}

/** The camera picture on the whole screen. Escape, Back and the cross close it. */
@Component({
  selector: 'app-picture-dialog',
  imports: [SurfaceFrame],
  template: `
    <app-surface-frame>
      @if (surface.data.url(); as url) {
        <img class="max-h-[80vh] w-full object-contain" [src]="url" alt="The camera picture" />
      }
    </app-surface-frame>
  `,
})
export class PictureDialog {
  protected readonly surface = injectSurface<PictureData>();
}
