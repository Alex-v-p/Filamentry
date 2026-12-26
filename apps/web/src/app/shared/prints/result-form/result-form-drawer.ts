import { Component } from '@angular/core';

import { injectSurface } from '../../ui/surface';
import { PrintResultForm } from './result-form';
import type { ResultFormInput, ResultFormOutcome } from './result-form-types';

/** The form as a drawer; below 900 px the same is a page. The form draws the frame itself. */
@Component({
  selector: 'app-result-form-drawer',
  imports: [PrintResultForm],
  template: `
    <app-print-result-form host="drawer" [input]="surface.data" (outcome)="surface.close($event)" />
  `,
})
export class ResultFormDrawer {
  protected readonly surface = injectSurface<ResultFormInput, ResultFormOutcome>();
}
