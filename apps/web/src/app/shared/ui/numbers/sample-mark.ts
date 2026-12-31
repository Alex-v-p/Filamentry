import { Component, input } from '@angular/core';

import { Status } from '../feedback/status';

/**
 * Says that the sample AI made this (board P12, state 13). It stands next to the text of every
 * answer, suggestion and run of the demo data, and is never left out.
 */
@Component({
  selector: 'app-sample-mark',
  imports: [Status],
  host: { class: 'inline-flex' },
  template: `<app-status pill kind="warn" icon="info" [words]="words()" />`,
})
export class SampleMark {
  /** `"Sample answer, no real AI"` for an answer; the short word beside a suggested tag. */
  readonly words = input('Sample');
}
