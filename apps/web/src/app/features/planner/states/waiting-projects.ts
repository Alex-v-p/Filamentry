import { Component, computed, input, output } from '@angular/core';
import { RouterLink } from '@angular/router';

import { OFFLINE_REASON_ID } from '../../../core/shell/connection';
import { Button } from '../../../shared/ui/button/button';
import { ProjectList } from '../../projects/project-list';
import { plannerLinks } from '../data/planner-links';
import type { PlanItem } from '../data/planner-store';
import { isNothingReserved, waitingHeading, waitingNames } from './waiting-words';

/** Projects are open and nothing is planned (board K24.24, with the list below it). */
@Component({
  selector: 'app-planner-waiting-projects',
  imports: [Button, ProjectList, RouterLink],
  host: { class: 'col g32' },
  templateUrl: './waiting-projects.html',
})
export class WaitingProjects {
  readonly items = input.required<readonly PlanItem[]>();

  readonly total = input.required<number>();

  readonly busy = input(false);

  readonly failed = input(false);

  readonly offline = input(false);

  /** A proposal that waits, after "Not now". */
  readonly proposalId = input<string | null>(null);

  readonly moreAsked = output<void>();

  readonly planAsked = output<void>();

  protected readonly offlineReason = OFFLINE_REASON_ID;

  protected readonly addLink = plannerLinks.addModels;

  protected readonly editLink = plannerLinks.whatToPrint;

  protected readonly proposalLink = plannerLinks.proposal;

  protected readonly heading = computed(() => waitingHeading(this.total()));

  protected readonly nothingReserved = computed(() =>
    isNothingReserved(this.items(), this.total()),
  );

  protected readonly names = computed(() => waitingNames(this.items(), this.total()));
}
