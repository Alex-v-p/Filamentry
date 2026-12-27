import { Component } from '@angular/core';

import { NotHereYet } from '../planner/states/not-here-yet';

/** Not built yet. Boards K51 to K54 (PL13). */
@Component({
  selector: 'app-projects-page',
  imports: [NotHereYet],
  host: { class: 'block' },
  template: '<app-planner-not-here-yet heading="The projects page isn’t here yet." />',
})
export class ProjectsPage {}
