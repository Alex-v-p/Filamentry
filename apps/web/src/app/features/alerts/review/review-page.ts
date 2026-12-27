import { Component, input } from '@angular/core';

/** The review of an alert with pictures (boards C3, C8, C15, C30). */
@Component({
  selector: 'app-review-page',
  template: '',
})
export class ReviewPage {
  /** The alert, from the address. */
  readonly id = input.required<string>();

  /** The picture that is open large, from `?picture=`. */
  readonly picture = input<string>();
}
