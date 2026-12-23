import { LiveAnnouncer } from '@angular/cdk/a11y';
import { DestroyRef, computed, inject, signal } from '@angular/core';

import { ApiProblem } from '../api/problem';

const TICK_MS = 250;

/** How long the server asks to wait after too many wrong tries; null for any other refusal. */
export function waitSecondsOf(problem: ApiProblem): number | null {
  const seconds = problem.context['retry_after_s'];

  return typeof seconds === 'number' && seconds > 0 ? Math.ceil(seconds) : null;
}

/** "1 second", "8 seconds". */
export function inSeconds(seconds: number): string {
  return seconds === 1 ? '1 second' : `${seconds} seconds`;
}

/** Counts a wait down. Nothing is sent by itself at 0. Call in an injection context. */
export function createWaitCountdown(over: () => void = () => undefined) {
  const secondsLeft = signal(0);
  const announcer = inject(LiveAnnouncer);
  let timer: ReturnType<typeof setInterval> | undefined;

  inject(DestroyRef).onDestroy(() => clearInterval(timer));

  return {
    secondsLeft: secondsLeft.asReadonly(),

    isWaiting: computed(() => secondsLeft() > 0),

    start(seconds: number): void {
      // By the clock, because a hidden tab runs its timers late.
      const endsAt = Date.now() + seconds * 1000;

      clearInterval(timer);
      secondsLeft.set(seconds);

      // Read out here, once. What counts down on screen is silent for screen readers.
      void announcer.announce(`Wait ${inSeconds(seconds)}`, 'polite');

      timer = setInterval(() => {
        const left = Math.max(0, Math.ceil((endsAt - Date.now()) / 1000));

        secondsLeft.set(left);

        if (left === 0) {
          clearInterval(timer);
          over();
        }
      }, TICK_MS);
    },
  };
}
