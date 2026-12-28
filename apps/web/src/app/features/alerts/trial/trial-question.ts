import { Component } from '@angular/core';

import { SurfaceFrame, SurfaceMain, SurfaceOther, injectSurface } from '../../../shared/ui/surface';

export interface Question {
  text: string;
  yes: string;
  no: string;
}

@Component({
  selector: 'app-trial-question',
  imports: [SurfaceFrame, SurfaceMain, SurfaceOther],
  template: `
    <app-surface-frame hasCross>
      <p>{{ surface.data.text }}</p>

      <button
        surfaceOther
        type="button"
        class="btn"
        data-surface-focus
        (click)="surface.requestClose()"
      >
        {{ surface.data.no }}
      </button>

      <button surfaceMain type="button" class="btn pri" (click)="surface.close(true)">
        {{ surface.data.yes }}
      </button>
    </app-surface-frame>
  `,
})
export class TrialQuestion {
  protected readonly surface = injectSurface<Question, true>();
}
