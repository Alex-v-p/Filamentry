import { Component, input } from '@angular/core';

/** One spool (H1, H2, H36, H40). */
@Component({
  selector: 'app-spool-page',
  template: '',
})
export class SpoolPage {
  readonly id = input.required<string>();
}
