import { Component, input } from '@angular/core';

/** Label your pictures. Built by the trial slice. */
@Component({
  selector: 'app-trial-label-page',
  template: '<h1 class="t1" tabindex="-1">Label your pictures</h1>',
})
export class TrialLabelPage {
  readonly picture = input<string>();

  /** `skipped` or `left-out`. */
  readonly show = input<string>();
}
