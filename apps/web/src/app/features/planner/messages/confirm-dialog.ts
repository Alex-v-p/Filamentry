/** A question before something that is asked first (boards K27.5 to K27.7 and K27.31). */
import { Component } from '@angular/core';

import { Button } from '../../../shared/ui/button/button';
import { SurfaceFrame, SurfaceMain, SurfaceOther, injectSurface } from '../../../shared/ui/surface';

export interface ConfirmQuestion {
  sentences: string[];
  confirm: string;
  cancel?: string;
  danger?: boolean;
}

@Component({
  selector: 'app-planner-confirm-dialog',
  imports: [Button, SurfaceFrame, SurfaceMain, SurfaceOther],
  template: `
    <app-surface-frame>
      @for (sentence of question.sentences; track $index) {
        <p>{{ sentence }}</p>
      }

      <button appButton surfaceOther data-surface-focus (click)="surface.requestClose()">
        {{ question.cancel ?? 'Cancel' }}
      </button>

      <button
        appButton
        surfaceMain
        [kind]="question.danger ? 'danger' : 'primary'"
        (click)="surface.close(true)"
      >
        {{ question.confirm }}
      </button>
    </app-surface-frame>
  `,
})
export class ConfirmDialog {
  protected readonly surface = injectSurface<ConfirmQuestion, boolean>();

  protected readonly question = this.surface.data;
}
