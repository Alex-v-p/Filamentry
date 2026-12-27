import { Component } from '@angular/core';

import { NotHereYet } from '../states/not-here-yet';

/** Not built yet. Board K39 (PL9). */
@Component({
  selector: 'app-planner-plates-page',
  imports: [NotHereYet],
  host: { class: 'block' },
  template: '<app-planner-not-here-yet heading="The list of plates isn’t here yet." />',
})
export class PlatesPage {}
