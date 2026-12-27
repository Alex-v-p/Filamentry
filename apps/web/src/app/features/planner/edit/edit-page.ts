import { Component } from '@angular/core';

import { NotHereYet } from '../states/not-here-yet';

/** Not built yet. Boards K1 to K3, K59 and K60 (PL11). */
@Component({
  selector: 'app-planner-edit-page',
  imports: [NotHereYet],
  host: { class: 'block' },
  template: '<app-planner-not-here-yet heading="Changing what to print isn’t possible yet." />',
})
export class EditPage {}
