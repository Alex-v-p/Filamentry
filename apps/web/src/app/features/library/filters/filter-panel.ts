/**
 * All filters: a panel on a computer (G31), a sheet on a phone (G38), which also holds "Sort by".
 */
import { Component, computed, inject, signal } from '@angular/core';

import { Viewport } from '../../../core/shell/viewport';
import {
  SubmitFeedback,
  SubmitFeedbackDirective,
  SubmitSummary,
  SwitchField,
} from '../../../shared/ui/forms';
import { Icon } from '../../../shared/ui/icon/icon';
import { filterSummary } from '../../../shared/ui/lists';
import { SurfaceFrame, SurfaceMain, SurfaceOther, injectSurface } from '../../../shared/ui/surface';
import type { LibraryAddress } from '../data/library-address';
import { emptyFilters } from '../data/library-filters';
import { LibraryStore } from '../data/library-store';
import type { SortOrder } from '../data/library-types';
import { orderWords, sortChoices } from '../sort/sort-words';
import { FILTERS, FilterId, FilterNames, summaryOf } from './filter-catalogue';
import { createFilterCounts } from './filter-choices';
import { FilterDraft } from './filter-draft';
import { FilterGroup } from './filter-group';
import { modelCount } from './filter-words';
import { FitsChoice } from './fits-choice';
import { isProven } from './proven';

export interface PanelData {
  address: LibraryAddress;

  /** The group that is open at the start. */
  filter: FilterId | 'fits' | null;
}

@Component({
  selector: 'app-filter-panel',
  imports: [
    FilterGroup,
    FitsChoice,
    Icon,
    SubmitFeedbackDirective,
    SubmitSummary,
    SurfaceFrame,
    SurfaceMain,
    SurfaceOther,
    SwitchField,
  ],
  templateUrl: './filter-panel.html',
})
export class FilterPanel {
  private readonly surface = injectSurface<PanelData>();

  private readonly address = this.surface.data.address;

  private readonly store = inject(LibraryStore);

  protected readonly viewport = inject(Viewport);

  protected readonly filters = FILTERS;

  protected readonly draft = new FilterDraft(this.address.filters());

  protected readonly counts = createFilterCounts(this.address, () => this.draft.usable());

  protected readonly isProvenPicked = computed(() => isProven(this.draft.filters()));

  protected readonly openGroups = signal<ReadonlySet<string>>(
    new Set(this.surface.data.filter ? [this.surface.data.filter] : []),
  );

  protected readonly revealGrams = () => this.openGroup('maxg');

  protected readonly revealSize = () => this.openGroup('size');

  protected readonly feedback = new SubmitFeedback({
    validate: () => this.draft.issues(),
    submit: () => this.apply(),
  });

  /** "Sort by" of the phone sheet; applied with the main button. Null: left as it is. */
  protected readonly pickedOrder = signal<SortOrder | null>(null);

  protected readonly sortWords = computed(() => {
    const picked = this.pickedOrder();

    return orderWords(picked ? { order: picked, reversed: false } : this.address.order());
  });

  protected readonly orders = computed(() => {
    const hasWords = !!this.address.filters().q.trim();

    return sortChoices(hasWords);
  });

  protected readonly chosenOrder = computed(() => this.pickedOrder() ?? this.address.order().order);

  /** Recently opened has its own fixed order. */
  protected readonly hasSort = computed(
    () => this.viewport.isPhone() && this.address.place().kind !== 'recent',
  );

  private readonly names = computed<FilterNames>(() => {
    const answer = this.counts.answer();

    return {
      tag: Object.fromEntries((answer?.library.tags ?? []).map((tag) => [tag.value, tag.label])),
      collection: Object.fromEntries(
        (this.store.contents()?.collections ?? []).map((one) => [one.id, one.name]),
      ),
    };
  });

  protected readonly summaries = computed(() =>
    Object.fromEntries(
      FILTERS.map((definition) => {
        const values = summaryOf(definition, this.draft.filters(), this.names());

        return [definition.id, values.length ? filterSummary(definition.name, values) : 'Any'];
      }),
    ),
  );

  protected readonly showWords = computed(() => {
    // Below 0: nothing on this device can tell, so no number is claimed.
    const total = this.counts.current()?.total;

    return total === undefined || total < 0 ? 'Show models' : `Show ${modelCount(total)}`;
  });

  protected toggleGroup(id: string): void {
    const groups = new Set(this.openGroups());

    if (!groups.delete(id)) {
      groups.add(id);
    }

    this.openGroups.set(groups);
  }

  protected clearAll(): void {
    this.draft.change(emptyFilters());
  }

  private openGroup(id: string): void {
    this.openGroups.update((groups) => new Set([...groups, id]));
  }

  private apply(): void {
    const order = this.pickedOrder();
    const isSavedSearch = this.address.place().kind === 'search';
    const changes = this.draft.changes();

    this.surface.close();

    // A saved search keeps its sort to itself, so there it is one of the changes.
    void this.address.set(order && isSavedSearch ? { ...changes, sort: order } : changes);

    if (order && !isSavedSearch) {
      // In the same turn, so the address takes both as one step; this also remembers the sort.
      void this.address.sortBy(order);
    }
  }
}
