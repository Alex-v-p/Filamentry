import { Component } from '@angular/core';

import { NotHereYet } from '../states/not-here-yet';

/** Not built yet. Boards K14 and K15 (PL10). */
@Component({
  selector: 'app-planner-risk-page',
  imports: [NotHereYet],
  host: { class: 'block' },
  template: '<app-planner-not-here-yet heading="The risk warning isn’t here yet." />',
})
export class RiskPage {}
