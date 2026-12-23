import { Location } from '@angular/common';
import { DestroyRef, Signal, computed, inject, untracked } from '@angular/core';
import { toSignal } from '@angular/core/rxjs-interop';
import { ActivatedRoute, Event, NavigationEnd, NavigationStart, Router } from '@angular/router';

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
   * back, or one forward when the change was itself Back. When the list there fails as well, the
   * next call goes on the same way, so it never returns to a failed step. Returns what tries the
   * change again, or null when there is no step to undo.
   */
  undoStep(): (() => void) | null;
}

const PAGE = 'page';

type Step = 'forward' | 'back';

/** Steps undone in a row, because each entry that an undo landed on failed too. */
interface Undo {
  step: Step;
  count: number;
  /** The address the owner asked for, which "Try again" returns to. */
  failedUrl: string;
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
  const query = toSignal(route.queryParamMap, { initialValue: route.snapshot.queryParamMap });
  let pending: Record<string, string[] | null> = {};
  let latestChange = 0;
  let pageNumber = pageNumberOf(location.getState());

  // The step in the history that led here; null when the last change made none.
  let lastStep: Step | null = null;

  let undo: Undo | null = null;

  // True from asking the browser to undo until it reports that move.
  let isUndoing = false;

  const follow = (event: Event) => {
    if (event instanceof NavigationStart) {
      const isPopstate = event.navigationTrigger === 'popstate';

      if (isPopstate && isUndoing && undo) {
        // Not a step of the owner: undoing it would lead straight back to what failed.
        lastStep = undo.step;
      } else if (isPopstate) {
        undo = null;
        lastStep = pageNumberOf(event.restoredState) < pageNumber ? 'back' : 'forward';
      } else {
        undo = null;
        lastStep = router.currentNavigation()?.extras.replaceUrl ? null : 'forward';
      }

      isUndoing = false;
    } else if (event instanceof NavigationEnd) {
      pageNumber = pageNumberOf(location.getState());
    }
  };
  const events = router.events.subscribe(follow);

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

  /**
   * The entry that a step leaves names its values in full, so that Back finds them again whatever
   * is remembered by then. Only the address changes; the router isn't told.
   */
  const writeInFull = (names: string[]) => {
    const missing = names.flatMap((name) => {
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

    location.replaceState(router.serializeUrl(tree), '', location.getState());
  };

  const navigate = (changes: Partial<FilterValues<Spec>>, replaceUrl: boolean) => {
    if (!replaceUrl) {
      writeInFull(Object.keys(changes));
    }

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

    const current: Undo = {
      step,
      count: (undo?.count ?? 0) + 1,
      failedUrl: undo?.failedUrl ?? router.url,
    };

    undo = current;
    lastStep = null;
    isUndoing = true;

    if (step === 'back') {
      location.forward();

      return () => location.historyGo(-current.count);
    }

    location.back();

    return () => void router.navigateByUrl(current.failedUrl);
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
