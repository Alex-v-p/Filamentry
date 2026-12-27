import { DOCUMENT } from '@angular/common';
import { DestroyRef, effect, inject, untracked } from '@angular/core';
import { Observable, of, switchMap } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import type { components } from '../../../core/api/generated/api';
import type { Resource } from '../../../core/data/resource';
import { Connection } from '../../../core/shell/connection';
import { ProjectChanges } from './project-changes';

export type PlanItem = components['schemas']['PlanItemView'];

/** The open projects, or the finished and stopped ones. */
export type ProjectsShown = components['schemas']['ProjectsShown'];

export interface PlanningList {
  items: PlanItem[];
  total: number;
}

/** How often a list asks for changes (D5, "Lists and details"). */
export const LIST_REFRESH_MS = 30_000;

export const PROJECTS_AT_ONCE = 24;

// The most the server gives in one answer.
const MOST_PER_REQUEST = 200;

export function readProjects(
  api: ApiClient,
  show: ProjectsShown,
  wanted: number,
  before: PlanItem[] = [],
): Observable<PlanningList> {
  const limit = Math.min(wanted - before.length, MOST_PER_REQUEST);
  const query = { show, limit, offset: before.length };

  return api.get('/api/v1/planner/items', { query }).pipe(
    switchMap((page) => {
      const items = [...before, ...page.items];

      if (page.items.length > 0 && items.length < Math.min(wanted, page.total)) {
        return readProjects(api, show, wanted, items);
      }

      return of({ items, total: page.total });
    }),
  );
}

/**
 * Reads the list again every 30 s, when the tab comes back into view, when the connection returns
 * and after a change to a project. Call in an injection context.
 */
export function keepProjectsFresh<Data>(list: Resource<Data>): void {
  const document = inject(DOCUMENT);
  const connection = inject(Connection);
  const changes = inject(ProjectChanges);
  const changesBefore = changes.latest();

  const refresh = () => {
    if (document.visibilityState !== 'hidden' && !list.busy()) {
      list.reload();
    }
  };

  const timer = setInterval(refresh, LIST_REFRESH_MS);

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
    // Also while a request is on its way: its answer can be from before the change.
    if (changes.latest() > changesBefore) {
      untracked(() => list.reload());
    }
  });
}
