import { Injectable, Signal, computed, signal } from '@angular/core';

/** A change that is known not to be stored; its values are kept until the tab closes. */
export interface UnsavedThing {
  id: string;
  /** What it is, as the messages call it. */
  name: string;
  /** What the change is about. */
  about: string;
  /** Opens the form again with the values that were typed. */
  reopen: () => void;
}

/**
 * The saves that have not ended: still waiting for an answer, or known to be unsaved. They outlive
 * the form that sent them, in memory only.
 *
 * It will use HTTP, and every HTTP answer is reported to `Connection`, so `Connection` must not
 * inject it up front: it takes it from its `Injector` when it needs it.
 */
@Injectable({ providedIn: 'root' })
export class PendingSaves {
  private readonly waitingCount = signal(0);

  private readonly unsavedThings = signal<readonly UnsavedThing[]>([]);

  /** How many saves are still being looked up. */
  readonly waiting: Signal<number> = this.waitingCount.asReadonly();

  readonly unsaved: Signal<readonly UnsavedThing[]> = this.unsavedThings.asReadonly();

  /** Whether leaving the app now would lose something. */
  readonly hasAny: Signal<boolean> = computed(
    () => this.waiting() > 0 || this.unsaved().length > 0,
  );

  /** Asks about everything that waits, without waiting for the next turn. */
  lookUpNow(): Promise<void> {
    return Promise.resolve();
  }

  /** Forgets everything, once the person has chosen to lose it. */
  discardAll(): void {
    this.unsavedThings.set([]);
  }
}
