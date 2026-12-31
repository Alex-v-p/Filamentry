/**
 * The timing of docs/design/D0.md, "Loading": the first 300 ms change nothing, a skeleton then
 * stays at least 400 ms, after 10 s a line is added and after 30 s it counts as not loaded.
 */
import { DestroyRef, Signal, effect, inject, signal, untracked } from '@angular/core';

import { ResourceStatus } from '../../../core/data/resource';

export const SKELETON_AFTER_MS = 300;
export const SKELETON_AT_LEAST_MS = 400;
export const SLOW_AFTER_MS = 10_000;
export const GIVE_UP_AFTER_MS = 30_000;

export type LoadView = 'blank' | 'skeleton' | 'content' | 'failed';

export interface LoadPhase {
  readonly view: Signal<LoadView>;
  /** "This is taking longer than usual." */
  readonly slow: Signal<boolean>;
  /** Counts the time anew, for "Try again". */
  restart(): void;
}

export interface LoadSource {
  readonly status: Signal<ResourceStatus>;
  /** A new failure must be seen even when the status reads the same as before. */
  readonly problem: Signal<unknown>;
}

/** Call in an injection context. */
export function createLoadPhase(source: () => LoadSource): LoadPhase {
  const view = signal<LoadView>('blank');
  const slow = signal(false);
  let timers: ReturnType<typeof setTimeout>[] = [];
  let skeletonSince = 0;
  let isWaiting = false;

  const stopTimers = () => {
    timers.forEach(clearTimeout);
    timers = [];
  };

  const after = (milliseconds: number, act: () => void) => {
    timers.push(setTimeout(act, milliseconds));
  };

  const show = (next: LoadView) => {
    slow.set(false);

    // A skeleton that flashes past is worse than one that stays a moment.
    const remaining = skeletonSince + SKELETON_AT_LEAST_MS - Date.now();

    if (untracked(view) === 'skeleton' && next !== 'blank' && remaining > 0) {
      after(remaining, () => view.set(next));
    } else {
      view.set(next);
    }
  };

  const wait = () => {
    stopTimers();
    slow.set(false);
    isWaiting = true;

    after(SKELETON_AFTER_MS, () => {
      if (view() !== 'skeleton') {
        skeletonSince = Date.now();
        view.set('skeleton');
      }
    });
    after(SLOW_AFTER_MS, () => slow.set(true));

    after(GIVE_UP_AFTER_MS, () => {
      // Still waiting for the same request: a late answer is shown when it arrives.
      slow.set(false);
      view.set('failed');
    });
  };

  const settle = (next: LoadView) => {
    stopTimers();
    isWaiting = false;
    show(next);
  };

  effect(() => {
    const { status, problem } = source();
    const current = status();

    problem();

    untracked(() => {
      switch (current) {
        case 'loading':
          if (!isWaiting) {
            wait();
          }
          break;
        case 'ready':
        case 'empty':
          settle('content');
          break;
        case 'failed':
          settle('failed');
          break;
        default:
          settle('blank');
      }
    });
  });

  inject(DestroyRef).onDestroy(stopTimers);

  return { view: view.asReadonly(), slow: slow.asReadonly(), restart: wait };
}
