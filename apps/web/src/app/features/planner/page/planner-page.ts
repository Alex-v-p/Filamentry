/** The planner (boards K24.24 and K41 to K44). The accepted plan joins here once there is one. */
import { Component, computed, inject } from '@angular/core';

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

  /** A "Show 24 more" that didn't arrive; the earlier rows stay. */
  protected readonly moreFailed = computed(
    () => this.store.list.outdated() && this.store.list.refreshFailed(),
  );
}
