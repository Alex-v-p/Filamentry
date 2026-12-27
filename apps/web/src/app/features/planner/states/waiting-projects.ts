import { Component, computed, input, output } from '@angular/core';

import { ProjectList } from '../../projects/project-list';
import type { PlanItem } from '../data/planner-store';
import { isNothingReserved, waitingHeading, waitingNames } from './waiting-words';

/**
 * Projects are open and nothing is planned (board K24.24, with the list below it). "See the new
 * plan" and "What to print" come with what they lead to.
 */
@Component({
  selector: 'app-planner-waiting-projects',
  imports: [ProjectList],
  host: { class: 'col g32' },
  templateUrl: './waiting-projects.html',
})
export class WaitingProjects {
  readonly items = input.required<readonly PlanItem[]>();

  readonly total = input.required<number>();

  readonly busy = input(false);

  readonly failed = input(false);

  readonly moreAsked = output<void>();

  protected readonly heading = computed(() => waitingHeading(this.total()));

  protected readonly nothingReserved = computed(() =>
    isNothingReserved(this.items(), this.total()),
  );

  protected readonly names = computed(() => waitingNames(this.items(), this.total()));
}
