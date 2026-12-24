import { Component, input } from '@angular/core';

/** Spool labels (H10, H25, H30). */
@Component({
  selector: 'app-labels-page',
  template: '',
})
export class LabelsPage {
  /** Record ids with commas, from the address; without them the page chooses. */
  readonly spools = input<string>();
}
