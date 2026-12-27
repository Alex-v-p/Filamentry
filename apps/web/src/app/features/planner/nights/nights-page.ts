import { Component } from '@angular/core';

import { NotHereYet } from '../states/not-here-yet';

/** Not built yet. Boards K12 and K13 (PL12). */
@Component({
  selector: 'app-planner-nights-page',
  imports: [NotHereYet],
  host: { class: 'block' },
  template: '<app-planner-not-here-yet heading="Comparing nights isn’t possible yet." />',
})
export class NightsPage {}
