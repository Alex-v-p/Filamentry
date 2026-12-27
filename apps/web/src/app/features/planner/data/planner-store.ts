import { DOCUMENT } from '@angular/common';
import { DestroyRef, Injectable, effect, inject, signal, untracked } from '@angular/core';
import { Observable, of, switchMap } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import type { components } from '../../../core/api/generated/api';
import { createResource } from '../../../core/data/resource';
import { Connection } from '../../../core/shell/connection';

export type PlanItem = components['schemas']['PlanItemView'];

export interface PlanningList {
  items: PlanItem[];
  total: number;
}

/** How often the page asks for changes (D5, "Lists and details"). */
export const LIST_REFRESH_MS = 30_000;

/** For row states and times, once there is a calculated plan. */
export const STATUS_REFRESH_MS = 5_000;

/** For the progress of a calculation. */
export const CALCULATION_POLL_MS = 1_000;

export const PROJECTS_AT_ONCE = 24;

// The most the server gives in one answer.
const MOST_PER_REQUEST = 200;

/**
 * What the planner page shows, read again every 30 s, when the tab comes back into view and when
 * the connection returns. Provide it on the page. A newer request cancels the older one, so a late
 * answer never replaces a newer one, and what was loaded stays while a refresh fails.
 */
@Injectable()
export class PlannerStore {
  private readonly api = inject(ApiClient);

  private readonly document = inject(DOCUMENT);

  /** How many projects the list asks for; "Show 24 more" raises it. */
  readonly wanted = signal(PROJECTS_AT_ONCE);

  readonly list = createResource<number, PlanningList>({
    params: () => this.wanted(),
    load: (wanted) => this.read(wanted, []),
    isEmpty: (list) => list.total === 0,
    keepPrevious: true,
  });

  constructor() {
    const timer = setInterval(() => this.refresh(), LIST_REFRESH_MS);
    const onVisibility = () => this.refresh();

    this.document.addEventListener('visibilitychange', onVisibility);

    inject(DestroyRef).onDestroy(() => {
      clearInterval(timer);
      this.document.removeEventListener('visibilitychange', onVisibility);
    });

    const connection = inject(Connection);

    effect(() => {
      if (connection.restored() > 0) {
        untracked(() => this.refresh());
      }
    });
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

  private refresh(): void {
    if (this.document.visibilityState !== 'hidden' && !this.list.busy()) {
      this.list.reload();
    }
  }

  private read(wanted: number, before: PlanItem[]): Observable<PlanningList> {
    const limit = Math.min(wanted - before.length, MOST_PER_REQUEST);
    const query = { limit, offset: before.length };

    return this.api.get('/api/v1/planner/items', { query }).pipe(
      switchMap((page) => {
        const items = [...before, ...page.items];

        if (page.items.length > 0 && items.length < Math.min(wanted, page.total)) {
          return this.read(wanted, items);
        }

        return of({ items, total: page.total });
      }),
    );
  }
}
