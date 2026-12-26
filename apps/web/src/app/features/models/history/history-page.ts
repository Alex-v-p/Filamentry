/** The whole print history (M35, M36). Filters and totals follow the address. */
import { Component, computed, inject, linkedSignal } from '@angular/core';
import { toSignal } from '@angular/core/rxjs-interop';
import { ActivatedRoute, Router, RouterLink } from '@angular/router';

import { Viewport } from '../../../core/shell/viewport';
import { Button } from '../../../shared/ui/button/button';
import { PickOption, Surfaces } from '../../../shared/ui/surface';
import { modelLinks } from '../data/model-links';
import { ModelStore } from '../data/model-store';
import { HistoryList } from './history-list';
import {
  FilterOptions,
  HistorySelects,
  SelectedFilters,
  askHistoryFilters,
} from './history-selects';
import {
  FIRST_ON_HISTORY_PAGE,
  HistoryFilters,
  MORE_PER_STEP,
  ResultFilter,
  filamentOf,
  filterRows,
  historyRows,
  revisionChoices,
  totals,
  totalsText,
  yearOf,
} from './history-values';

const RESULTS: readonly ResultFilter[] = ['all', 'good', 'failed', 'cancelled'];

const RESULT_NAMES: Record<ResultFilter, string> = {
  all: 'All',
  good: 'Good',
  failed: 'Failed',
  cancelled: 'Cancelled',
};

@Component({
  selector: 'app-history-page',
  imports: [Button, HistoryList, HistorySelects, RouterLink],
  templateUrl: './history-page.html',
})
export class HistoryPage {
  protected readonly store = inject(ModelStore);

  protected readonly viewport = inject(Viewport);

  private readonly router = inject(Router);

  private readonly surfaces = inject(Surfaces);

  // The filters stand in the address of the "prints" route below this frame.
  private readonly query = toSignal(inject(ActivatedRoute).queryParamMap, { requireSync: true });

  protected readonly resultNames = RESULT_NAMES;

  protected readonly modelLink = computed(() => modelLinks.model(this.store.modelId()!));

  private readonly rows = computed(() => {
    const detail = this.store.detail.data();

    return detail ? historyRows(detail) : [];
  });

  private readonly labels = computed(() =>
    [...(this.store.data()?.revisions ?? [])]
      .sort((first, second) => second.added_at.localeCompare(first.added_at))
      .map((revision) => revision.label),
  );

  protected readonly filters = computed<HistoryFilters>(() => {
    const query = this.query();
    const result = query.get('result') as ResultFilter;

    return {
      result: RESULTS.includes(result) ? result : 'all',
      revision: query.get('rev'),
      filament: query.get('filament'),
      year: query.get('year'),
    };
  });

  protected readonly found = computed(() => filterRows(this.rows(), this.filters(), this.labels()));

  /** A new filter starts with the first rows again. */
  private readonly shownCount = linkedSignal({
    source: this.filters,
    computation: () => FIRST_ON_HISTORY_PAGE,
  });

  protected readonly shown = computed(() => this.found().slice(0, this.shownCount()));

  protected readonly olderCount = computed(() =>
    Math.min(MORE_PER_STEP, this.found().length - this.shown().length),
  );

  protected readonly summary = computed(() => totalsText(totals(this.found())));

  /** "Cancelled" only gets a button when there is one. */
  protected readonly resultChoices = computed(() => {
    const hasCancelled = totals(this.rows()).cancelled > 0;

    return RESULTS.filter((result) => result !== 'cancelled' || hasCancelled);
  });

  protected readonly options = computed<FilterOptions>(() => ({
    revision: withAll('All revisions', revisionChoices(this.labels(), this.rows())),
    filament: withAll('All filament', distinct(this.rows().map((row) => filamentOf(row.print)))),
    year: withAll('All years', distinct(this.rows().map((row) => yearOf(row.print))).reverse()),
  }));

  /** On a phone these three are behind one button. */
  protected readonly filterCount = computed(() => {
    const { revision, filament, year } = this.filters();

    return [revision, filament, year].filter((value) => value !== null).length;
  });

  protected showMore(): void {
    this.shownCount.update((count) => count + MORE_PER_STEP);
  }

  protected showResult(result: ResultFilter): void {
    this.navigate({ result: result === 'all' ? null : result });
  }

  protected select({ revision, filament, year }: SelectedFilters): void {
    this.navigate({ rev: revision, filament, year });
  }

  protected async openFilters(origin: EventTarget | null): Promise<void> {
    const filters = this.filters();
    const chosen = await askHistoryFilters(
      this.surfaces,
      {
        options: this.options(),
        selected: filters,
        countWith: (selected) =>
          filterRows(this.rows(), { ...filters, ...selected }, this.labels()).length,
      },
      origin as HTMLElement,
    );

    if (chosen) {
      this.select(chosen);
    }
  }

  private navigate(queryParams: Record<string, string | null>): void {
    void this.router.navigate([], { queryParams, queryParamsHandling: 'merge', replaceUrl: true });
  }
}

function distinct(values: readonly (string | null)[]): { value: string; text: string }[] {
  const known = [...new Set(values.filter((value): value is string => value !== null))].sort();

  return known.map((value) => ({ value, text: value }));
}

function withAll(all: string, options: { value: string; text: string }[]): PickOption<string>[] {
  return [{ value: '', text: all }, ...options];
}
