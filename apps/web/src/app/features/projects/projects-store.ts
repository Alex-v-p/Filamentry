import { Injectable, inject, signal } from '@angular/core';
import { forkJoin, map } from 'rxjs';

import { ApiClient } from '../../core/api/api-client';
import { createResource } from '../../core/data/resource';
import { urlFilters } from '../../core/data/url-filters';
import { projectsAddress } from '../planner/data/planner-address';
import {
  PROJECTS_AT_ONCE,
  type PlanningList,
  type ProjectsShown,
  keepProjectsFresh,
  readProjects,
} from '../planner/data/read-projects';

export interface ProjectsOnPage extends PlanningList {
  show: ProjectsShown;

  /** Of both chips, whichever is on. */
  totals: Record<ProjectsShown, number>;
}

/** What the projects page shows. Provide it on the page. */
@Injectable()
export class ProjectsStore {
  private readonly api = inject(ApiClient);

  readonly filters = urlFilters(projectsAddress);

  private readonly wanted = signal<Record<ProjectsShown, number>>({
    open: PROJECTS_AT_ONCE,
    finished: PROJECTS_AT_ONCE,
  });

  readonly list = createResource<{ show: ProjectsShown; wanted: number }, ProjectsOnPage>({
    params: () => {
      const show = this.show();

      return { show, wanted: this.wanted()[show] };
    },
    load: ({ show, wanted }) => {
      const other = show === 'open' ? 'finished' : 'open';

      return forkJoin([
        readProjects(this.api, show, wanted),
        // Only its number is needed.
        readProjects(this.api, other, 1),
      ]).pipe(
        map(([list, { total }]) => ({
          ...list,
          show,
          totals: { [show]: list.total, [other]: total } as Record<ProjectsShown, number>,
        })),
      );
    },
    isEmpty: (list) => list.total === 0,
    keepPrevious: true,
  });

  constructor() {
    keepProjectsFresh(this.list);
  }

  /** ASSUMPTION(needs-you): that chip comes with the status of a project; its address reads Open. */
  show(): ProjectsShown {
    return this.filters.values().show === 'finished' ? 'finished' : 'open';
  }

  /** Also retries a failed "Show 24 more". */
  showMore(): void {
    const show = this.show();
    const next = (this.list.data()?.items.length ?? 0) + PROJECTS_AT_ONCE;

    if (next === this.wanted()[show]) {
      this.list.reload();
    } else {
      this.wanted.update((wanted) => ({ ...wanted, [show]: next }));
    }
  }
}
