import { Component } from '@angular/core';

import { SurfaceFrame, injectSurface } from '../../ui/surface';
import { PrintResultForm } from './result-form';
import type { ResultFormInput, ResultFormOutcome } from './result-form-types';

/** The form as a drawer; below 900 px the same is a page. */
@Component({
  selector: 'app-result-form-drawer',
  imports: [PrintResultForm, SurfaceFrame],
  template: `
    <app-surface-frame>
      <app-print-result-form
        host="drawer"
        [input]="surface.data"
        (outcome)="surface.close($event)"
      />
    </app-surface-frame>
  `,
})
export class ResultFormDrawer {
  protected readonly surface = injectSurface<ResultFormInput, ResultFormOutcome>();
}
