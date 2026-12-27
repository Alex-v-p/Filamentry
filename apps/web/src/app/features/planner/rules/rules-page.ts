import { Component } from '@angular/core';

import { NotHereYet } from '../states/not-here-yet';

/** Not built yet. Boards K4 and K5 (PL12). */
@Component({
  selector: 'app-planner-rules-page',
  imports: [NotHereYet],
  host: { class: 'block' },
  template: '<app-planner-not-here-yet heading="The planner’s rules page isn’t here yet." />',
})
export class RulesPage {}
