import { Component, input, output } from '@angular/core';

import type { PlanRow } from '../data/plan-types';

/** "Plates in order" (boards K55, K56 and K61). Draws nothing yet (PL9). */
@Component({
  selector: 'app-plate-table',
  template: '',
})
export class PlateTable {
  readonly rows = input.required<readonly PlanRow[]>();

  /** A proposal's table has no marking actions. */
  readonly isProposal = input(false);

  readonly menuAsked = output<{ row: PlanRow; origin: HTMLElement }>();
}
