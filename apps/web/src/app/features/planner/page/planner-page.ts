/** The planner (boards K24.24 and K41 to K44). The accepted plan joins here once there is one. */
import { Component, computed, inject } from '@angular/core';
import { RouterLink } from '@angular/router';

import { Connection } from '../../../core/shell/connection';
import { Viewport } from '../../../core/shell/viewport';
import {
  LoadContent,
  LoadEmpty,
  LoadSkeleton,
  LoadState,
  SkeletonRows,
  SkeletonText,
} from '../../../shared/ui/feedback';
import { plannerLinks } from '../data/planner-links';
import { PlannerStore } from '../data/planner-store';
import { FirstUse } from '../states/first-use';
import { WaitingProjects } from '../states/waiting-projects';

@Component({
  selector: 'app-planner-page',
  imports: [
    FirstUse,
    LoadContent,
    LoadEmpty,
    LoadSkeleton,
    LoadState,
    RouterLink,
    SkeletonRows,
    SkeletonText,
    WaitingProjects,
  ],
  providers: [PlannerStore],
  templateUrl: './planner-page.html',
  host: { class: 'block' },
})
export class PlannerPage {
  protected readonly store = inject(PlannerStore);

  protected readonly connection = inject(Connection);

  protected readonly viewport = inject(Viewport);

  /** Also without an open project: a stopped one is opened again there. */
  protected readonly projectsLink = plannerLinks.projects;

  /** A "Show 24 more" that didn't arrive; the earlier rows stay. */
  protected readonly moreFailed = computed(
    () => this.store.list.outdated() && this.store.list.refreshFailed(),
  );
}
