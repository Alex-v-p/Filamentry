/** All plates of the accepted plan: search, filter, order and choose several (K29, K30, K39). */
import { Component, computed, inject, signal } from '@angular/core';

import { ApiClient } from '../../../core/api/api-client';
import type { components } from '../../../core/api/generated/api';
import { createResource } from '../../../core/data/resource';
import { urlFilters } from '../../../core/data/url-filters';
import { Viewport } from '../../../core/shell/viewport';
import { Button } from '../../../shared/ui/button/button';
import {
  LoadContent,
  LoadEmpty,
  LoadSkeleton,
  LoadState,
  SkeletonRows,
} from '../../../shared/ui/feedback';
import { SearchField } from '../../../shared/ui/forms';
import { Surfaces, openMenu } from '../../../shared/ui/surface';
import { plateListAddress } from '../data/planner-address';
import { keepProjectsFresh } from '../data/read-projects';
import { PlateMenus } from '../menus/plate-menus';
import { plateRow } from './plate-row';
import { PlateTable } from './plate-table';

type PlateFilter = components['schemas']['PlannerPlateFilter'];

type PlateSort = components['schemas']['PlateSort'];

const PAGE = 24;

const MOST = 200;

const FILTERS: { value: PlateFilter; text: string }[] = [
  { value: 'all', text: 'All' },
  { value: 'to_print', text: 'To print' },
  { value: 'left_out', text: 'Left out' },
  { value: 'to_confirm', text: 'To confirm' },
  { value: 'finished', text: 'Finished' },
];

const SORTS: { value: PlateSort; text: string }[] = [
  { value: 'plan', text: 'Plan order' },
  { value: 'number', text: 'Plate number' },
  { value: 'longest', text: 'Longest print first' },
  { value: 'most_filament', text: 'Most filament first' },
];

@Component({
  selector: 'app-planner-plates-page',
  imports: [
    Button,
    LoadContent,
    LoadEmpty,
    LoadSkeleton,
    LoadState,
    PlateTable,
    SearchField,
    SkeletonRows,
  ],
  host: { class: 'col g16' },
  templateUrl: './plates-page.html',
})
export class PlatesPage {
  private readonly api = inject(ApiClient);

  private readonly surfaces = inject(Surfaces);

  protected readonly plateMenus = inject(PlateMenus);

  protected readonly viewport = inject(Viewport);

  protected readonly address = urlFilters(plateListAddress);

  private readonly wanted = signal(PAGE);

  protected readonly filter = computed<PlateFilter>(
    () => FILTERS.find((one) => one.value === this.address.values().filter)?.value ?? 'all',
  );

  private readonly sort = computed<PlateSort>(
    () => SORTS.find((one) => one.value === this.address.values().sort)?.value ?? 'plan',
  );

  protected readonly sortText = computed(
    () => SORTS.find((one) => one.value === this.sort())!.text,
  );

  protected readonly plates = createResource({
    params: () => ({
      q: this.address.values().q,
      filter: this.filter(),
      sort: this.sort(),
      limit: this.wanted(),
    }),
    load: (query) => this.api.get('/api/v1/planner/plates', { query }),
    keepPrevious: true,
  });

  protected readonly rows = computed(() => (this.plates.data()?.items ?? []).map(plateRow));

  /** A chip without plates isn't offered, except for the one that is on. */
  protected readonly chips = computed(() => {
    const counts = this.plates.data()?.counts ?? {};

    return FILTERS.filter(
      (one) => one.value === 'all' || one.value === this.filter() || (counts[one.value] ?? 0) > 0,
    ).map((one) => ({ ...one, count: counts[one.value] ?? 0 }));
  });

  /** The run ids that are ticked; null while nothing is being chosen. */
  protected readonly ticked = signal<ReadonlySet<string> | null>(null);

  private readonly chosenRows = computed(() =>
    (this.plates.data()?.items ?? []).filter((row) => this.ticked()?.has(row.plate.run_id)),
  );

  protected readonly chosenCount = computed(() => this.chosenRows().length);

  /** "Leave out" isn't there for printing or finished plates. */
  protected readonly canLeaveOut = computed(
    () =>
      this.chosenCount() > 0 &&
      this.chosenRows().every((row) => !row.has_started && row.status !== 'left_out_by_you'),
  );

  /** A plate that started prints from its spool already. */
  protected readonly canChooseSpool = computed(
    () => !this.chosenRows().some((row) => row.has_started),
  );

  constructor() {
    keepProjectsFresh(this.plates);
  }

  protected search(q: string): void {
    this.wanted.set(PAGE);
    this.ticked.update((ticked) => (ticked ? new Set() : null));
    void this.address.set({ q });
  }

  protected choose(filter: PlateFilter): void {
    this.wanted.set(PAGE);
    this.ticked.update((ticked) => (ticked ? new Set() : null));
    void this.address.set({ filter: filter === 'all' ? '' : filter });
  }

  protected openSort(event: Event): void {
    openMenu(this.surfaces, {
      title: 'Order',
      origin: event.currentTarget as HTMLElement,
      entries: SORTS.map((one) => ({
        text: one.text,
        chosen: one.value === this.sort(),
        run: () => void this.address.set({ sort: one.value === 'plan' ? '' : one.value }),
      })),
    });
  }

  protected showMore(): void {
    this.wanted.set(Math.min(this.wanted() + PAGE, MOST));
  }

  protected tick(runId: string): void {
    this.ticked.update((ticked) => {
      const next = new Set(ticked);

      if (!next.delete(runId)) {
        next.add(runId);
      }

      return next;
    });
  }

  protected startChoosing(): void {
    this.ticked.set(new Set());
  }

  protected stopChoosing(): void {
    this.ticked.set(null);
  }

  protected readonly needsChoice = signal(false);
  protected chooseSpool(event: Event): void {
    const rows = this.chosenRows();

    if (!rows.length) {
      this.needsChoice.set(true);
      (event.currentTarget as HTMLElement).ownerDocument
        .querySelector<HTMLElement>(
          'app-planner-plates-page input[type=checkbox],app-planner-plates-page [role=checkbox]',
        )
        ?.focus();
    }
    if (rows.length > 0) {
      void this.plateMenus.chooseSpool(rows, event.currentTarget as HTMLElement);
    }
  }

  protected leaveOut(event: Event): void {
    void this.plateMenus.leaveOut(this.chosenRows(), event.currentTarget as HTMLElement);
  }
}
