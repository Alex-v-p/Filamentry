/**
 * The last 20 entries about one thing (boards F12.7 and F41.2). It needs only its kind and ID, so
 * that the pages of spools, models, plans and prints can use it.
 */
import { Component, computed, inject, input } from '@angular/core';
import { RouterLink } from '@angular/router';

import { ApiClient } from '../../../core/api/api-client';
import { createResource } from '../../../core/data/resource';
import { formatTime, localDay } from '../../../core/format/instant';
import { LoadContent, LoadSkeleton } from '../../../shared/ui/feedback/load-slots';
import { LoadState } from '../../../shared/ui/feedback/load-state';
import { SkeletonText } from '../../../shared/ui/feedback/skeletons';
import { injectLocalNow } from '../../../shared/ui/forms/fields/local-now';
import { DemoMark } from '../../../shared/ui/numbers/demo-mark';
import {
  SurfaceFrame,
  SurfaceOpener,
  SurfaceRef,
  injectSurface,
} from '../../../shared/ui/surface';
import type { Entry } from '../data/activity-types';
import { dayAndMonth } from '../data/entry-words';
import { entriesWord } from '../data/filter-words';
import { Sentence } from '../list/sentence';

const SHOWN = 20;

@Component({
  selector: 'app-item-history',
  imports: [DemoMark, LoadContent, LoadSkeleton, LoadState, RouterLink, Sentence, SkeletonText],
  host: { class: 'col g16' },
  template: `
    <app-load-state
      variant="part"
      [resource]="history"
      failedTitle="The history didn’t load"
      safeText="Nothing is lost."
      what="Loading the history of one item"
    >
      <ng-template appLoadSkeleton>
        <app-skeleton-text [lines]="6" />
      </ng-template>

      <ng-template appLoadContent>
        @if (rows().length) {
          <header class="col g4">
            <p>
              <b>{{ item()?.name }}</b>

              @if (item()?.code; as code) {
                <span class="m"> {{ code }}</span>
              }

              <app-demo-mark class="ml-2" [demo]="isDemo()" />
            </p>

            <p class="s m">{{ count() }}</p>
          </header>

          <ul>
            @for (row of rows(); track row.id) {
              <li class="border-line py-3 not-first:border-t">
                <p class="s m">{{ row.when }}</p>

                <p class="b"><app-sentence [parts]="row.sentence" /></p>

                @if (row.detail.length) {
                  <p class="s m"><app-sentence [parts]="row.detail" /></p>
                }
              </li>
            }
          </ul>

          <a class="link" routerLink="/activity" [queryParams]="{ item: id() }">
            Open in Activity
          </a>
        } @else {
          <p class="m">Nothing has happened yet</p>
        }
      </ng-template>
    </app-load-state>
  `,
})
export class ItemHistory {
  /** As the history calls it, such as `spool` or `model`. */
  readonly kind = input.required<string>();

  readonly id = input.required<string>();

  private readonly api = inject(ApiClient);

  private readonly now = injectLocalNow();

  protected readonly history = createResource({
    params: () => this.id(),
    load: (id) => this.api.get('/api/v1/activity', { query: { item_id: [id], limit: SHOWN } }),
  });

  protected readonly item = computed(() => {
    const entries = this.history.data()?.items ?? [];
    const items = entries.flatMap((entry) => entry.items);

    // The newest entry has the newest name.
    return items.find((item) => item.id === this.id() && item.kind === this.kind()) ?? null;
  });

  /** Only the suggestions say whether a thing came with the demo data. */
  private readonly known = createResource({
    params: () => {
      const name = this.item()?.name;

      return name && name.length >= 2 ? name : undefined;
    },
    load: (text) => this.api.get('/api/v1/activity/suggestions', { query: { text } }),
  });

  protected readonly isDemo = computed(
    () => this.known.data()?.find((one) => one.id === this.id())?.is_demo ?? false,
  );

  protected readonly count = computed(() => entriesWord(this.history.data()?.total ?? 0));

  protected readonly rows = computed(() => {
    const entries = this.history.data()?.items ?? [];

    return entries.map((entry) => this.rowOf(entry));
  });

  private rowOf(entry: Entry) {
    const own = entry.items.find((item) => item.id === this.id());
    const day = localDay(entry.occurred_at)!;
    const today = this.now().day;
    const date = day === today ? 'Today' : dayAndMonth(day, today);

    return {
      id: entry.id,
      when: `${date}, ${formatTime(entry.occurred_at)}`,
      sentence: own?.sentence.length ? own.sentence : entry.sentence,
      detail: own?.detail.length ? own.detail : entry.detail,
    };
  }
}

interface HistoryData {
  kind: string;

  id: string;
}

@Component({
  selector: 'app-item-history-drawer',
  imports: [ItemHistory, SurfaceFrame],
  template: `
    <app-surface-frame>
      <app-item-history [kind]="data.kind" [id]="data.id" />
    </app-surface-frame>
  `,
})
class ItemHistoryDrawer {
  protected readonly data = injectSurface<HistoryData>().data;
}

/** A drawer of 480 px, a page on the phone. "Open in Activity" leaves it behind. */
export function openItemHistory(
  surfaces: SurfaceOpener,
  origin: HTMLElement,
  data: HistoryData,
): SurfaceRef<void> {
  return surfaces.open<ItemHistoryDrawer, HistoryData, void>(ItemHistoryDrawer, {
    kind: 'drawer',
    title: 'History',
    origin,
    data,
  });
}
