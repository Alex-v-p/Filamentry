import { Component } from '@angular/core';

import { Icon } from '../../../shared/ui/icon/icon';
import { SurfaceFrame, injectSurface } from '../../../shared/ui/surface';

export interface PictureData {
  /** Reads the picture as it is now, so that the full screen stays live. */
  url: () => string | null;

  isLive: () => boolean;

  /** Its age, or "Last picture 18:21, not live". */
  caption: () => string;
}

/** The camera picture on the whole screen. Escape, Back and the cross close it. */
@Component({
  selector: 'app-picture-dialog',
  imports: [Icon, SurfaceFrame],
  template: `
    <app-surface-frame>
      @if (surface.data.url(); as url) {
        <figure class="relative">
          <img
            class="max-h-[80vh] w-full object-contain"
            alt="The camera picture"
            [class.brightness-50]="!surface.data.isLive()"
            [class.grayscale]="!surface.data.isLive()"
            [src]="url"
          />

          <figcaption
            class="s absolute top-3 left-3 flex h-8 items-center gap-2 rounded-lg bg-black/80 px-3 font-semibold text-white"
          >
            <app-icon [name]="surface.data.isLive() ? 'cam' : 'clock'" />
            {{ surface.data.caption() }}
          </figcaption>
        </figure>
      }
    </app-surface-frame>
  `,
})
export class PictureDialog {
  protected readonly surface = injectSurface<PictureData>();
}
