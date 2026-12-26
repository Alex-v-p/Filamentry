/** Pausing always asks once, and names the length and the end (D6, "Connection details"). */
import { Component } from '@angular/core';

import { Button } from '../../../shared/ui/button/button';
import { SurfaceFrame, SurfaceMain, SurfaceOther, injectSurface } from '../../../shared/ui/surface';
import type { PauseLength } from './monitoring';

export interface PauseData {
  length: PauseLength;

  /** `"19:26"` for one hour. */
  until: string;
}

export const PAUSE_TITLES: Record<PauseLength, string> = {
  hour: 'Pause monitoring for 1 hour?',
  morning: 'Pause monitoring until tomorrow?',
  until_on: 'Pause monitoring until you turn it on?',
};

function endWords({ length, until }: PauseData): string {
  if (length === 'until_on') {
    return 'until you turn it on';
  }

  return length === 'morning' ? 'until tomorrow, 07:00' : `until ${until}`;
}

@Component({
  selector: 'app-pause-dialog',
  imports: [Button, SurfaceFrame, SurfaceMain, SurfaceOther],
  template: `
    <app-surface-frame>
      <p class="m">
        Filamentry lets go of the printer {{ end }}. A running print goes on. You get no alerts,
        also not when a print fails.
      </p>

      <button appButton surfaceOther data-surface-focus (click)="surface.requestClose()">
        Keep watching
      </button>

      <button appButton surfaceMain kind="primary" (click)="surface.close(true)">
        Pause monitoring
      </button>
    </app-surface-frame>
  `,
})
export class PauseDialog {
  protected readonly surface = injectSurface<PauseData, true>();

  protected readonly end = endWords(this.surface.data);
}
