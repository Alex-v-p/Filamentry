import { Component, input } from '@angular/core';

import { NotHereYet } from '../states/not-here-yet';

/** Not built yet. Boards K20 and K21 (PL13). */
@Component({
  selector: 'app-planner-versions-page',
  imports: [NotHereYet],
  host: { class: 'block' },
  template: '<app-planner-not-here-yet heading="Earlier versions aren’t here yet." />',
})
export class VersionsPage {
  /** From the address; without it the newest one. */
  readonly version = input<string>();
}
