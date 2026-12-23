import { Signal, computed, inject } from '@angular/core';
import { toSignal } from '@angular/core/rxjs-interop';
import { ActivatedRoute, Router } from '@angular/router';

/** How one filter is written in the query string. An empty list leaves it out of the URL. */
export interface FilterCodec<Value> {
  fallback: Value;
  read(values: string[]): Value;
  write(value: Value): string[];
}

export function textFilter(): FilterCodec<string> {
  return {
    fallback: '',
    read: (values) => values[0] ?? '',
    write: (value) => (value ? [value] : []),
  };
}

export function listFilter(): FilterCodec<string[]> {
  return {
    fallback: [],
    read: (values) => values,
    write: (value) => value,
  };
}

export function flagFilter(): FilterCodec<boolean> {
  return {
    fallback: false,
    read: (values) => values[0] === 'true',
    write: (value) => (value ? ['true'] : []),
  };
}

export function choiceFilter<Choice extends string>(
  choices: readonly Choice[],
  fallback: Choice,
): FilterCodec<Choice> {
  return {
    fallback,
    read: (values) => choices.find((choice) => choice === values[0]) ?? fallback,
    write: (value) => (value === fallback ? [] : [value]),
  };
}

export function pageFilter(): FilterCodec<number> {
  return {
    fallback: 1,
    read: (values) => (/^[1-9]\d{0,6}$/.test(values[0] ?? '') ? Number(values[0]) : 1),
    write: (value) => (value > 1 ? [String(value)] : []),
  };
}

type FilterSpec = Record<string, FilterCodec<unknown>>;

export type FilterValues<Spec extends FilterSpec> = {
  [Name in keyof Spec]: Spec[Name] extends FilterCodec<infer Value> ? Value : never;
};

export interface UrlFilters<Spec extends FilterSpec> {
  readonly values: Signal<FilterValues<Spec>>;
  /** Anything but the page differs from its default; tells "no results" from "nothing yet". */
  readonly isFiltered: Signal<boolean>;
  /** Changing a filter goes back to the first page. */
  set(changes: Partial<FilterValues<Spec>>): Promise<boolean>;
  clear(): Promise<boolean>;
}

const PAGE = 'page';

/**
 * Keeps filters in the URL, so that reload and a shared link show the same list. Every change is a
 * step in the history: Back undoes it.
 */
export function urlFilters<Spec extends FilterSpec>(spec: Spec): UrlFilters<Spec> {
  const route = inject(ActivatedRoute);
  const router = inject(Router);
  const query = toSignal(route.queryParamMap, { initialValue: route.snapshot.queryParamMap });
  let pending: Record<string, string[] | null> = {};
  let latestChange = 0;

  const values = computed(
    () =>
      Object.fromEntries(
        Object.entries(spec).map(([name, codec]) => [name, codec.read(query().getAll(name))]),
      ) as FilterValues<Spec>,
    { equal: (first, second) => JSON.stringify(first) === JSON.stringify(second) },
  );

  const set = (changes: Partial<FilterValues<Spec>>) => {
    // A second change may arrive before the first navigation finished, so they are collected.
    for (const [name, value] of Object.entries(changes)) {
      const written = spec[name].write(value);

      pending[name] = written.length ? written : null;
    }

    if (PAGE in spec && !(PAGE in changes)) {
      pending[PAGE] = null;
    }

    const queryParams = { ...pending };
    const change = ++latestChange;

    return router
      .navigate([], {
        relativeTo: route,
        queryParams,
        queryParamsHandling: 'merge',
      })
      .finally(() => {
        // Refused or failed changes are dropped too. Only a newer `set` keeps them collected.
        if (change === latestChange) {
          pending = {};
        }
      });
  };

  return {
    values,
    isFiltered: computed(() =>
      Object.entries(spec).some(
        ([name, codec]) => name !== PAGE && codec.write(values()[name]).length > 0,
      ),
    ),
    set,
    clear: () =>
      set(
        Object.fromEntries(
          Object.entries(spec).map(([name, codec]) => [name, codec.fallback]),
        ) as Partial<FilterValues<Spec>>,
      ),
  };
}
