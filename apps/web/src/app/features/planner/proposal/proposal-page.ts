import { Component, input } from '@angular/core';

import { NotHereYet } from '../states/not-here-yet';

/** Not built yet. Boards A18, A19 and others (PL10). */
@Component({
  selector: 'app-planner-proposal-page',
  imports: [NotHereYet],
  host: { class: 'block' },
  template: '<app-planner-not-here-yet heading="Proposed plans aren’t here yet." />',
})
export class ProposalPage {
  /** From the address. */
  readonly id = input.required<string>();
}
