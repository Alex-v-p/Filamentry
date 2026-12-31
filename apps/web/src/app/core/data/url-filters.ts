import { Location } from '@angular/common';
import { DestroyRef, Signal, computed, inject, untracked } from '@angular/core';
import { toSignal } from '@angular/core/rxjs-interop';
import { ActivatedRoute, NavigationEnd, Router } from '@angular/router';

import { SurfaceHistory } from '../../shared/ui/surface/surface-history';

/** How one filter is written in the query string. An empty list leaves it out of the URL. */
export interface FilterCodec<Value> {
  fallback: Value;
  read(values: string[]): Value;
  write(value: Value): string[];
  /**
   * For a value that an address without this filter doesn't always give back, such as a sort the
   * browser remembers: writes it out, also when it is the default.
   */
  writeInFull?(value: Value): string[];
  /** A sort order: in the address, but it doesn't narrow the list. */
  isOrder?: boolean;

  /** A place inside the results, such as the page: every other change starts it anew. */
  restartsOnChange?: boolean;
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

/** A yes/no filter written as `name=1`. */
export function oneFlag(): FilterCodec<boolean> {
  return {
    fallback: false,
    read: (values) => values[0] === '1',
    write: (value) => (value ? ['1'] : []),
  };
}

/** How many rows are shown, for "Show 24 more": `step`, or a larger multiple of it. */
export function shownFilter(step: number): FilterCodec<number> {
  return {
    fallback: step,
    read: (values) => {
      const shown = /^[1-9]\d{0,5}$/.test(values[0] ?? '') ? Number(values[0]) : step;

      return shown > step ? Math.ceil(shown / step) * step : step;
    },
    write: (value) => (value > step ? [String(value)] : []),
    isOrder: true,
    restartsOnChange: true,
  };
}

export function pageFilter(): FilterCodec<number> {
  return {
    fallback: 1,
    restartsOnChange: true,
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

  /** The names in the address in the order they were added, those of this list only. */
  readonly namesInAddress: Signal<string[]>;

  /**
   * Takes names and values that say nothing out of the address, without a step in the history.
   */
  tidy(): Promise<boolean>;

  /**
   * Writes to the address without a step in the history, such as how many items "Show 24 more"
   * shows. The page stays.
   */
  replace(changes: Partial<FilterValues<Spec>>): Promise<boolean>;

  /**
   * Call when rows arrive (`(loaded)` of LoadState), so that `undoStep` knows which entry of the
   * history they belong to.
   */
  rowsLoaded(): void;

  /**
   * For a change whose list didn't load: the address goes straight back to the rows still shown,
   * past other steps that never loaded. Returns what tries the change again, or null when there is
   * no step to undo.
   */
  undoStep(): (() => void) | null;
}

/** The entry of the history that the rows on screen belong to. */
interface ShownRows {
  /** Null once a newer step has taken the place of the entry. */
  pageNumber: number | null;

  url: string;

  /** The filters they answer, as text. */
  filters: string;
}

/** Angular's number of the page in the history (`canceledNavigationResolution: 'computed'`). */
function pageNumberOf(state: unknown): number {
  const number = (state as Record<string, unknown> | null | undefined)?.['ɵrouterPageId'];

  return typeof number === 'number' ? number : 0;
}

/**
 * Keeps filters in the URL, so that reload and a shared link show the same list. Every change made
 * with `set` is a step in the history: Back undoes it.
 */
export function urlFilters<Spec extends FilterSpec>(spec: Spec): UrlFilters<Spec> {
  const route = inject(ActivatedRoute);
  const router = inject(Router);
  const location = inject(Location);
  const history = inject(SurfaceHistory);
  const query = toSignal(route.queryParamMap, { initialValue: route.snapshot.queryParamMap });
  let pending: Record<string, string[] | null> = {};
  let latestChange = 0;
  let pageNumber = pageNumberOf(location.getState());
  let shown: ShownRows | null = null;

  const events = router.events.subscribe((event) => {
    if (event instanceof NavigationEnd) {
      pageNumber = pageNumberOf(location.getState());
      followRows();
    }
  });

  inject(DestroyRef).onDestroy(() => events.unsubscribe());

  const values = computed(
    () => {
      const address = query();

      // Untracked: what a codec remembers must not change the values of an address already shown.
      return untracked(
        () =>
          Object.fromEntries(
            Object.entries(spec).map(([name, codec]) => [name, codec.read(address.getAll(name))]),
          ) as FilterValues<Spec>,
      );
    },
    { equal: (first, second) => JSON.stringify(first) === JSON.stringify(second) },
  );

  const filtersAsText = () => JSON.stringify(untracked(values));

  const rowsLoaded = () => {
    shown = { pageNumber, url: router.url, filters: filtersAsText() };
  };

  /** After a navigation. Rows can also arrive just before its end, when it still has no number. */
  const followRows = () => {
    if (!shown) {
      return;
    }

    const navigation = router.currentNavigation();
    const isNewStep = navigation?.trigger !== 'popstate' && !navigation?.extras.replaceUrl;

    if (shown.filters === filtersAsText()) {
      shown = { ...shown, pageNumber, url: router.url };
    } else if (isNewStep && shown.pageNumber !== null && pageNumber <= shown.pageNumber) {
      shown = { ...shown, pageNumber: null };
    }
  };

  /**
   * The entry that a step leaves names its values in full, so that Back finds them again whatever
   * is remembered by then. Only the address changes; the router isn't told.
   */
  const writeInFull = () => {
    const missing = Object.keys(spec).flatMap((name) => {
      const codec = spec[name];

      if (!codec.writeInFull || query().has(name)) {
        return [];
      }

      return [[name, codec.writeInFull(values()[name])]];
    });

    if (!missing.length) {
      return;
    }

    const tree = router.createUrlTree([], {
      relativeTo: route,
      queryParams: Object.fromEntries(missing),
      queryParamsHandling: 'merge',
    });
    const url = router.serializeUrl(tree);

    location.replaceState(url, '', location.getState());

    if (shown?.pageNumber === pageNumber) {
      shown = { ...shown, url };
    }
  };

  const navigate = (changes: Partial<FilterValues<Spec>>, replaceUrl: boolean) => {
    // A second change may arrive before the first navigation finished, so they are collected.
    for (const [name, value] of Object.entries(changes)) {
      const written = spec[name].write(value);

      pending[name] = written.length ? written : null;
    }

    // A step to other results starts at their first page.
    if (!replaceUrl) {
      for (const [name, codec] of Object.entries(spec)) {
        if (codec.restartsOnChange && !(name in changes)) {
          pending[name] = null;
        }
      }
    }

    const change = ++latestChange;

    const start = async () => {
      // A newer change takes this one along.
      if (change !== latestChange) {
        return false;
      }

      if (!replaceUrl) {
        writeInFull();
      }

      return router.navigate([], {
        relativeTo: route,
        queryParams: { ...pending },
        queryParamsHandling: 'merge',
        replaceUrl,
      });
    };

    return history.onPageEntry(start).finally(() => {
      // Refused or failed changes are dropped too. Only a newer change keeps them collected.
      if (change === latestChange) {
        pending = {};
      }
    });
  };

  const set = (changes: Partial<FilterValues<Spec>>) => navigate(changes, false);

  const undoStep = () => {
    const failedPage = pageNumberOf(location.getState());
    const failedUrl = router.url;

    if (!shown || shown.pageNumber === failedPage) {
      return null;
    }

    if (shown.pageNumber === null) {
      const { url } = shown;

      void history.onPageEntry(() => router.navigateByUrl(url, { replaceUrl: true }));
    } else {
      void history.moveBy(shown.pageNumber - failedPage);
    }

    return () => {
      const steps = failedPage - pageNumberOf(location.getState());

      // An entry further back is still there; one further on may have been replaced since.
      if (steps < 0) {
        void history.moveBy(steps);
      } else {
        void router.navigateByUrl(failedUrl);
      }
    };
  };

  const tidy = () => {
    const address = query();
    const read = untracked(values);
    const changes: Record<string, unknown> = {};

    for (const name of address.keys) {
      const written = spec[name]?.write(read[name]) ?? [];
      const isAsWritten =
        written.length === address.getAll(name).length &&
        address.getAll(name).every((value) => written.includes(value));

      if (!isAsWritten && !spec[name]?.writeInFull) {
        changes[name] = spec[name] ? read[name] : null;
      }
    }

    if (Object.keys(changes).length === 0) {
      return Promise.resolve(true);
    }

    const queryParams = Object.fromEntries(
      Object.entries(changes).map(([name, value]) => {
        const written = spec[name]?.write(value) ?? [];

        return [name, written.length ? written : null];
      }),
    );

    return history.onPageEntry(() =>
      router.navigate([], {
        relativeTo: route,
        queryParams,
        queryParamsHandling: 'merge',
        replaceUrl: true,
      }),
    );
  };

  return {
    values,
    isFiltered: computed(() =>
      Object.entries(spec).some(
        ([name, codec]) =>
          !codec.restartsOnChange && !codec.isOrder && codec.write(values()[name]).length > 0,
      ),
    ),
    namesInAddress: computed(() => query().keys.filter((name) => name in spec)),
    tidy,
    set,
    clear: () =>
      set(
        Object.fromEntries(
          Object.entries(spec).map(([name, codec]) => [name, codec.fallback]),
        ) as Partial<FilterValues<Spec>>,
      ),
    replace: (changes) => navigate(changes, true),
    rowsLoaded,
    undoStep,
  };
}
