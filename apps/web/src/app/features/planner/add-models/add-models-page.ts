import { Component } from '@angular/core';

import { NotHereYet } from '../states/not-here-yet';

/** Not built yet. Boards K31 to K33 (PL11). */
@Component({
  selector: 'app-planner-add-models-page',
  imports: [NotHereYet],
  host: { class: 'block' },
  template: '<app-planner-not-here-yet heading="Adding models from here isn’t possible yet." />',
})
export class AddModelsPage {}
