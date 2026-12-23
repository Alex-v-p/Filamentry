import { Location } from '@angular/common';
import { DestroyRef, Signal, computed, inject } from '@angular/core';
import { toSignal } from '@angular/core/rxjs-interop';
import { ActivatedRoute, Event, NavigationEnd, NavigationStart, Router } from '@angular/router';

/** How one filter is written in the query string. An empty list leaves it out of the URL. */
export interface FilterCodec<Value> {
  fallback: Value;
  read(values: string[]): Value;
  write(value: Value): string[];
  /** A sort order: in the address, but it doesn't narrow the list. */
  isOrder?: boolean;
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

  /**
   * Writes to the address without a step in the history, such as how many items "Show 24 more"
   * shows. The page stays.
   */
  replace(changes: Partial<FilterValues<Spec>>): Promise<boolean>;

  /**
   * For a change whose list didn't load: the address goes back to the rows still shown, one step
   * back, or one forward when the change was itself Back. Returns what tries the change again, or
   * null when there is no step to undo.
   */
  undoStep(): (() => void) | null;
}

const PAGE = 'page';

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
  const query = toSignal(route.queryParamMap, { initialValue: route.snapshot.queryParamMap });
  let pending: Record<string, string[] | null> = {};
  let latestChange = 0;
  let pageNumber = pageNumberOf(location.getState());

  // The step in the history that led here; null when the last change made none.
  let lastStep: 'forward' | 'back' | null = null;

  const follow = (event: Event) => {
    if (event instanceof NavigationStart) {
      if (event.navigationTrigger === 'popstate') {
        lastStep = pageNumberOf(event.restoredState) < pageNumber ? 'back' : 'forward';
      } else {
        lastStep = router.currentNavigation()?.extras.replaceUrl ? null : 'forward';
      }
    } else if (event instanceof NavigationEnd) {
      pageNumber = pageNumberOf(location.getState());
    }
  };
  const events = router.events.subscribe(follow);

  inject(DestroyRef).onDestroy(() => events.unsubscribe());

  const values = computed(
    () =>
      Object.fromEntries(
        Object.entries(spec).map(([name, codec]) => [name, codec.read(query().getAll(name))]),
      ) as FilterValues<Spec>,
    { equal: (first, second) => JSON.stringify(first) === JSON.stringify(second) },
  );

  const navigate = (changes: Partial<FilterValues<Spec>>, replaceUrl: boolean) => {
    // A second change may arrive before the first navigation finished, so they are collected.
    for (const [name, value] of Object.entries(changes)) {
      const written = spec[name].write(value);

      pending[name] = written.length ? written : null;
    }

    // A step to other results starts at their first page.
    if (!replaceUrl && PAGE in spec && !(PAGE in changes)) {
      pending[PAGE] = null;
    }

    const queryParams = { ...pending };
    const change = ++latestChange;

    return router
      .navigate([], {
        relativeTo: route,
        queryParams,
        queryParamsHandling: 'merge',
        replaceUrl,
      })
      .finally(() => {
        // Refused or failed changes are dropped too. Only a newer change keeps them collected.
        if (change === latestChange) {
          pending = {};
        }
      });
  };

  const set = (changes: Partial<FilterValues<Spec>>) => navigate(changes, false);

  const undoStep = () => {
    const step = lastStep;

    if (step === null) {
      return null;
    }

    const failedUrl = router.url;

    lastStep = null;

    if (step === 'back') {
      location.forward();

      return () => location.back();
    }

    location.back();

    return () => void router.navigateByUrl(failedUrl);
  };

  return {
    values,
    isFiltered: computed(() =>
      Object.entries(spec).some(
        ([name, codec]) =>
          name !== PAGE && !codec.isOrder && codec.write(values()[name]).length > 0,
      ),
    ),
    set,
    clear: () =>
      set(
        Object.fromEntries(
          Object.entries(spec).map(([name, codec]) => [name, codec.fallback]),
        ) as Partial<FilterValues<Spec>>,
      ),
    replace: (changes) => navigate(changes, true),
    undoStep,
  };
}
