import { Component, signal } from '@angular/core';

import { RadioField } from '../../../shared/ui/forms';
import { Button } from '../../../shared/ui/button/button';
import { SurfaceFrame, SurfaceMain, SurfaceOther, injectSurface } from '../../../shared/ui/surface';
import { Label, choices } from './trial-words';

@Component({
  selector: 'app-trial-change-label',
  imports: [Button, RadioField, SurfaceFrame, SurfaceMain, SurfaceOther],
  template: `
    <app-surface-frame hasCross>
      <app-radio-field label="Choose a label" [choices]="choices" [(value)]="label" />

      <button appButton surfaceOther (click)="surface.requestClose()">Cancel</button>

      <button appButton surfaceMain kind="primary" (click)="choose()">Save label</button>
    </app-surface-frame>
  `,
})
export class TrialChangeLabel {
  protected readonly surface = injectSurface<Label | null, Label>();

  protected readonly label = signal(this.surface.data);

  protected readonly choices = choices;

  protected choose(): void {
    const label = this.label();

    if (label) {
      this.surface.close(label);
    }
  }
}
