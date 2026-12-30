import { DOCUMENT } from '@angular/common';
import { DestroyRef, Injectable, effect, inject, untracked } from '@angular/core';
import { forkJoin, map, of, switchMap } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import { createResource } from '../../../core/data/resource';
import { Connection } from '../../../core/shell/connection';
import { ProjectChanges } from './project-changes';
import type { AcceptedRow, HoursSettings, PageView } from './page-types';
import { LIST_REFRESH_MS } from './read-projects';

export const PLATES_AT_ONCE = 200;

/** Row states and times of a running plan follow the printer this often. */
const STATUS_REFRESH_MS = 5_000;

export interface PlanPageData {
  page: PageView;

  /** The first plates in the order of the plan; empty without a plan. */
  rows: AcceptedRow[];

  platesTotal: number;

  /** Only read with a plan, for the block "Your rules". */
  hours: HoursSettings | null;
}

/**
 * What `/planner` shows of the plan. A newer request cancels the older one, so a late answer never
 * replaces a newer one, and what was loaded stays while a refresh fails. Provide it on the page.
 */
@Injectable()
export class PlanPageStore {
  private readonly api = inject(ApiClient);

  readonly plan = createResource<true, PlanPageData>({
    params: () => true,
    load: () =>
      this.api.get('/api/v1/planner/page').pipe(
        switchMap((page) => {
          if (page.state !== 'plan') {
            return of({ page, rows: [], platesTotal: 0, hours: null });
          }

          const query = { limit: PLATES_AT_ONCE };

          // Settings can change without replacing the accepted plan.
          return forkJoin([
            this.api.get('/api/v1/planner/plates', { query }),
            this.api.get('/api/v1/planner/settings'),
          ]).pipe(
            map(([plates, hours]) => ({
              page,
              rows: plates.items,
              platesTotal: plates.total,
              hours,
            })),
          );
        }),
      ),
    keepPrevious: true,
  });

  constructor() {
    const document = inject(DOCUMENT);
    const connection = inject(Connection);
    const changes = inject(ProjectChanges);
    const changesBefore = changes.latest();

    let waited = 0;

    const refresh = () => {
      if (document.visibilityState !== 'hidden' && !this.plan.busy()) {
        waited = 0;
        this.plan.reload();
      }
    };

    const timer = setInterval(() => {
      waited += STATUS_REFRESH_MS;

      const isRunning = this.plan.data()?.page.state === 'plan';

      if (isRunning || waited >= LIST_REFRESH_MS) {
        refresh();
      }
    }, STATUS_REFRESH_MS);

    document.addEventListener('visibilitychange', refresh);

    inject(DestroyRef).onDestroy(() => {
      clearInterval(timer);
      document.removeEventListener('visibilitychange', refresh);
    });

    effect(() => {
      if (connection.restored() > 0) {
        untracked(refresh);
      }
    });

    effect(() => {
      if (changes.latest() > changesBefore) {
        untracked(() => this.plan.reload());
      }
    });
  }
}
