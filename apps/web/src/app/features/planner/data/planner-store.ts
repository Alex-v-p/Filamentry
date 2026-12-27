import { Injectable, inject, signal } from '@angular/core';

import { ApiClient } from '../../../core/api/api-client';
import { createResource } from '../../../core/data/resource';
import {
  PROJECTS_AT_ONCE,
  type PlanningList,
  keepProjectsFresh,
  readProjects,
} from './read-projects';

export { LIST_REFRESH_MS, PROJECTS_AT_ONCE } from './read-projects';
export type { PlanItem, PlanningList } from './read-projects';

/** For row states and times, once there is a calculated plan. */
export const STATUS_REFRESH_MS = 5_000;

/** For the progress of a calculation. */
export const CALCULATION_POLL_MS = 1_000;

/**
 * What the planner page shows. Provide it on the page. A newer request cancels the older one, so a
 * late answer never replaces a newer one, and what was loaded stays while a refresh fails.
 */
@Injectable()
export class PlannerStore {
  private readonly api = inject(ApiClient);

  /** How many projects the list asks for; "Show 24 more" raises it. */
  readonly wanted = signal(PROJECTS_AT_ONCE);

  readonly list = createResource<number, PlanningList>({
    params: () => this.wanted(),
    load: (wanted) => readProjects(this.api, 'open', wanted),
    isEmpty: (list) => list.total === 0,
    keepPrevious: true,
  });

  constructor() {
    keepProjectsFresh(this.list);
  }

  /** Also retries a failed "Show 24 more". */
  showMore(): void {
    const loaded = this.list.data()?.items.length ?? 0;
    const next = loaded + PROJECTS_AT_ONCE;

    if (next === this.wanted()) {
      this.list.reload();
    } else {
      this.wanted.set(next);
    }
  }
}
