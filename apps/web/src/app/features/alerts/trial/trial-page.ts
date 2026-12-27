import { Component, input } from '@angular/core';

/** The trial. Built by the trial slice. */
@Component({
  selector: 'app-trial-page',
  template: '<h1 class="t1" tabindex="-1">The trial</h1>',
})
export class TrialPage {
  readonly sensitivity = input<string>();

  /** `new=1`: the start page of a new trial next to an old result. */
  readonly new = input<string>();
}
