import { Component, input } from '@angular/core';

import type { Visit } from '../data/plan-types';

/** "When you're needed" (D5, "Day timeline"). Draws nothing yet (PL8). */
@Component({
  selector: 'app-visit-list',
  template: '',
})
export class VisitList {
  readonly visits = input.required<readonly Visit[]>();

  /** How many are shown before "Show all": 12, on a phone 4. */
  readonly limit = input(12);
}
