import { Component, input } from '@angular/core';

/** What it got wrong. Built by the trial slice. */
@Component({
  selector: 'app-trial-wrong-page',
  template: '<h1 class="t1" tabindex="-1">What it got wrong</h1>',
})
export class TrialWrongPage {
  readonly sensitivity = input<string>();

  /** `missed` or `false`. */
  readonly show = input<string>();

  readonly page = input<string>();
}
