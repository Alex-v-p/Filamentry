import { Component } from '@angular/core';

import { NotHereYet } from '../states/not-here-yet';

/** Not built yet. Boards K22 and K23 (PL13). */
@Component({
  selector: 'app-planner-start-now-page',
  imports: [NotHereYet],
  host: { class: 'block' },
  template: '<app-planner-not-here-yet heading="What you can start now isn’t here yet." />',
})
export class StartNowPage {}
