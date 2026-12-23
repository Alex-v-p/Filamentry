import { Signal, computed, signal } from '@angular/core';
import { Observable, firstValueFrom } from 'rxjs';

import { ApiProblem } from '../api/problem';

/**
 * `changed_elsewhere` is its own state: another device saved first, so the owner has to see the
 * current record before saving again. What was typed stays in the form.
 */
export type SaveStatus = 'idle' | 'saving' | 'saved' | 'changed_elsewhere' | 'failed';

export interface SaveState {
  readonly status: Signal<SaveStatus>;
  readonly problem: Signal<ApiProblem | null>;
  /** The record's version on the server after `changed_elsewhere`, when the API says it. */
  readonly currentVersion: Signal<number | null>;
  /** Resolves with `undefined` when it failed, or when a save is already under way. */
  save<Result>(request: Observable<Result>): Promise<Result | undefined>;
  reset(): void;
}

export function createSaveState(): SaveState {
  const status = signal<SaveStatus>('idle');
  const problem = signal<ApiProblem | null>(null);

  return {
    status: status.asReadonly(),
    problem: problem.asReadonly(),
    currentVersion: computed(() => {
      const version = problem()?.context['current_version'];

      return typeof version === 'number' ? version : null;
    }),
    save: async <Result>(request: Observable<Result>) => {
      if (status() === 'saving') {
        return undefined;
      }

      status.set('saving');
      problem.set(null);

      try {
        const result = await firstValueFrom(request);

        status.set('saved');
        return result;
      } catch (error) {
        const failure = ApiProblem.from(error);
        const isStale = failure.status === 409 && failure.code === 'changed_elsewhere';

        problem.set(failure);
        status.set(isStale ? 'changed_elsewhere' : 'failed');
        return undefined;
      }
    },
    reset: () => {
      status.set('idle');
      problem.set(null);
    },
  };
}
