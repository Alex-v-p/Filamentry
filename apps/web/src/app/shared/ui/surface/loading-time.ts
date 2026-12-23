import { signal } from '@angular/core';

const SKELETON_AFTER_MS = 300;

const SKELETON_AT_LEAST_MS = 400;

const SLOW_AFTER_MS = 10_000;

const GIVE_UP_AFTER_MS = 30_000;

/**
 * - `quiet`: too short to show anything yet.
 * - `slow`: the skeleton stays, with a way to try again.
 * - `overdue`: counts as not loaded; a late answer is still shown.
 * - `done`: there is an answer, and it may be shown.
 */
export type LoadingPhase = 'quiet' | 'skeleton' | 'slow' | 'overdue' | 'done';

/**
 * What to show while something loads (docs/design/D0.md, "Loading"). A stopgap for this folder:
 * slice d0-lists owns the shared one, `createLoadPhase` in shared/ui/feedback.
 */
export class LoadingTime {
  private readonly current = signal<LoadingPhase>('done');

  readonly phase = this.current.asReadonly();

  private timers: ReturnType<typeof setTimeout>[] = [];

  /** The skeleton has just appeared, and would only flash when it left now. */
  private mustStay = false;

  private hasAnswer = false;

  start(): void {
    this.stop();
    this.mustStay = false;
    this.hasAnswer = false;
    this.current.set('quiet');

    this.after(SKELETON_AFTER_MS, () => {
      this.mustStay = true;
      this.current.set('skeleton');
    });
    this.after(SKELETON_AFTER_MS + SKELETON_AT_LEAST_MS, () => {
      this.mustStay = false;

      if (this.hasAnswer) {
        this.finish();
      }
    });
    this.after(SLOW_AFTER_MS, () => this.current.set('slow'));
    this.after(GIVE_UP_AFTER_MS, () => this.current.set('overdue'));
  }

  finish(): void {
    this.hasAnswer = true;

    if (!this.mustStay) {
      this.stop();
      this.current.set('done');
    }
  }

  stop(): void {
    this.timers.forEach(clearTimeout);
    this.timers = [];
  }

  private after(milliseconds: number, act: () => void): void {
    this.timers.push(setTimeout(act, milliseconds));
  }
}
