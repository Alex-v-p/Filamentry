import { Component } from '@angular/core';

import { NotHereYet } from '../states/not-here-yet';

/** Not built yet. Boards K6 to K9 (PL12). */
@Component({
  selector: 'app-planner-fit-page',
  imports: [NotHereYet],
  host: { class: 'block' },
  template: '<app-planner-not-here-yet heading="The fit check isn’t here yet." />',
})
export class FitPage {}
