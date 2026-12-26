import { DestroyRef, Signal, computed, effect, inject, signal, untracked } from '@angular/core';
import { Observable, Subscription, defer } from 'rxjs';

import { ApiProblem } from '../api/problem';
import { Clock } from '../format/clock';
import { SessionCache } from './session-cache';

/**
 * - `idle`: nothing was asked yet.
 * - `loading`: the first answer is on its way.
 * - `ready` / `empty`: there is data to show; see `refreshing` and `refreshFailed`.
 * - `failed`: there is nothing to show.
 */
export type ResourceStatus = 'idle' | 'loading' | 'ready' | 'empty' | 'failed';

export interface ResourceOptions<Params, Data> {
  /** Reads signals; `undefined` means "do not load yet". */
  params: () => Params | undefined;
  load: (params: Params) => Observable<Data>;
  isEmpty?: (data: Data) => boolean;
  /**
   * Show the earlier answer while a different one loads, and keep it when that one fails, such as
   * the next page of a list.
   */
  keepPrevious?: boolean;
}

export interface Resource<Data> {
  readonly data: Signal<Data | undefined>;
  readonly status: Signal<ResourceStatus>;
  /** The latest failure, also while older data is still shown. */
  readonly problem: Signal<ApiProblem | null>;
  readonly busy: Signal<boolean>;
  readonly refreshing: Signal<boolean>;
  readonly refreshFailed: Signal<boolean>;
  /** The data shown answers earlier parameters. */
  readonly outdated: Signal<boolean>;
  readonly ageSeconds: Signal<number | null>;
  /** When the data shown was loaded, in milliseconds since 1970. */
  readonly updatedAt: Signal<number | null>;
  reload(): void;
  /**
   * For the answer of a write, so that no extra read is needed. Call before saving: the returned
   * function stores the answer only while the same thing is still asked for.
   */
  setter(): (data: Data) => void;
  /**
   * Changes the data shown, for what is already known to be so. A request on its way goes on, a
   * failure stays, and the data still counts as the answer to what it answered before.
   */
  change(update: (data: Data) => Data): void;
}

interface State<Data> {
  data: Data | undefined;
  dataKey: string | null;
  requestedKey: string | null;
  updatedAt: number | null;
  problem: ApiProblem | null;
  busy: boolean;
}

const INITIAL: State<never> = {
  data: undefined,
  dataKey: null,
  requestedKey: null,
  updatedAt: null,
  problem: null,
  busy: false,
};

/** Loads whenever the parameters change. Call in an injection context. */
export function createResource<Params, Data>(
  options: ResourceOptions<Params, Data>,
): Resource<Data> {
  const clock = inject(Clock);
  const state = signal<State<Data>>(INITIAL);
  let request: Subscription | null = null;
  let current: { params: Params; key: string } | null = null;

  const cancel = () => {
    request?.unsubscribe();
    request = null;
  };

  const start = () => {
    if (!current) {
      return;
    }

    const { params, key } = current;

    cancel();

    state.update((previous) => {
      const isSame = previous.requestedKey === key;
      const keep = options.keepPrevious || previous.dataKey === key;

      return {
        data: keep ? previous.data : undefined,
        dataKey: keep ? previous.dataKey : null,
        updatedAt: keep ? previous.updatedAt : null,
        requestedKey: key,
        problem: isSame ? previous.problem : null,
        busy: true,
      };
    });

    request = defer(() => options.load(params)).subscribe({
      next: (data) =>
        state.set({
          data,
          dataKey: key,
          requestedKey: key,
          updatedAt: Date.now(),
          problem: null,
          busy: false,
        }),
      error: (error: unknown) => {
        const problem = ApiProblem.from(error);

        state.update((previous) => {
          // Old data may stay for a failed refresh of the same thing, and in a list for a failed
          // change of page, filter or sort. Never for something that is gone.
          const isSameThing = previous.dataKey === key;
          const keep = (isSameThing || options.keepPrevious === true) && problem.status !== 404;

          return {
            data: keep ? previous.data : undefined,
            dataKey: keep ? previous.dataKey : null,
            updatedAt: keep ? previous.updatedAt : null,
            requestedKey: key,
            problem,
            busy: false,
          };
        });
      },
    });
  };

  const cache = inject(SessionCache);

  effect(() => {
    // Signing in again reads everything anew.
    cache.generation();

    const params = options.params();

    untracked(() => {
      if (params === undefined) {
        cancel();
        current = null;
        state.set(INITIAL);
        return;
      }

      const key = JSON.stringify(params);

      if (key === current?.key) {
        return;
      }

      current = { params, key };

      const { dataKey, requestedKey, problem } = state();
      const isUndoingFailedChange = problem !== null && dataKey === key && requestedKey !== key;

      if (isUndoingFailedChange) {
        // The data shown already answers these parameters, so nothing is loaded again.
        cancel();
        state.update((previous) => ({
          ...previous,
          requestedKey: key,
          problem: null,
          busy: false,
        }));
      } else {
        start();
      }
    });
  });

  const unregister = cache.register(() => {
    cancel();
    current = null;
    state.set(INITIAL);
  });

  inject(DestroyRef).onDestroy(() => {
    cancel();
    unregister();
  });

  const data = computed(() => state().data);
  const problem = computed(() => state().problem);
  const busy = computed(() => state().busy);

  const status = computed<ResourceStatus>(() => {
    const value = data();

    if (value !== undefined) {
      return options.isEmpty?.(value) ? 'empty' : 'ready';
    }

    if (busy()) {
      return 'loading';
    }

    return problem() ? 'failed' : 'idle';
  });

  return {
    data,
    status,
    problem,
    busy,
    refreshing: computed(() => busy() && data() !== undefined),
    refreshFailed: computed(() => problem() !== null && data() !== undefined),
    outdated: computed(() => data() !== undefined && state().dataKey !== state().requestedKey),
    ageSeconds: computed(() => {
      const updatedAt = state().updatedAt;

      return updatedAt === null ? null : Math.max(0, Math.floor((clock.now() - updatedAt) / 1000));
    }),
    updatedAt: computed(() => state().updatedAt),
    reload: start,
    change: (update) =>
      state.update((previous) =>
        previous.data === undefined ? previous : { ...previous, data: update(previous.data) },
      ),
    setter: () => {
      const key = current?.key;

      return (value) => {
        if (key === undefined || current?.key !== key) {
          return;
        }

        cancel();
        state.set({
          data: value,
          dataKey: key,
          requestedKey: key,
          updatedAt: Date.now(),
          problem: null,
          busy: false,
        });
      };
    },
  };
}
