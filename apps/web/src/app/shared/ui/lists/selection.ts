/**
 * Selection mode of a list, table or grid. Changing page keeps the selection; changing filters,
 * sort or search clears it.
 */
import { Signal, computed, linkedSignal, signal } from '@angular/core';

export interface SelectionOptions {
  /** Filters, sort and search as one text, without the page. */
  query?: () => string;
}

export interface Selection {
  /** The tick boxes show. */
  readonly selecting: Signal<boolean>;
  readonly ids: Signal<ReadonlySet<string>>;
  readonly count: Signal<number>;
  start(): void;
  end(): void;
  /** With `range`, everything between the previous tick and this one gets the same state. */
  toggle(id: string, pageIds: readonly string[], range?: boolean): void;
  setPage(pageIds: readonly string[], selected: boolean): void;
  /** Everything found, over all pages. */
  selectAll(ids: readonly string[]): void;
  /**
   * After an action on several. When some failed, only those stay selected; else the ticks stay,
   * except those of `goneIds`, the rows that left the list, such as archived ones.
   */
  finishAction(failedIds: readonly string[], goneIds?: readonly string[]): void;
}

export function createSelection(options: SelectionOptions = {}): Selection {
  const selecting = signal(false);
  const ids = linkedSignal<string, ReadonlySet<string>>({
    source: () => options.query?.() ?? '',
    computation: () => new Set(),
  });
  let anchor: string | null = null;

  const change = (changed: readonly string[], selected: boolean) => {
    const next = new Set(ids());

    for (const id of changed) {
      if (selected) {
        next.add(id);
      } else {
        next.delete(id);
      }
    }

    ids.set(next);
  };

  const end = () => {
    selecting.set(false);
    ids.set(new Set());
    anchor = null;
  };

  return {
    selecting: selecting.asReadonly(),
    ids: ids.asReadonly(),
    count: computed(() => ids().size),
    start: () => selecting.set(true),
    end,
    toggle: (id, pageIds, range = false) => {
      const selected = !ids().has(id);
      const from = anchor === null ? -1 : pageIds.indexOf(anchor);
      const to = pageIds.indexOf(id);

      if (range && from >= 0 && to >= 0) {
        change(pageIds.slice(Math.min(from, to), Math.max(from, to) + 1), selected);
      } else {
        change([id], selected);
      }

      anchor = id;
    },
    setPage: change,
    selectAll: (all) => ids.set(new Set(all)),
    finishAction: (failedIds, goneIds = []) => {
      if (failedIds.length > 0) {
        ids.set(new Set(failedIds));
      } else {
        change(goneIds, false);
      }
    },
  };
}
