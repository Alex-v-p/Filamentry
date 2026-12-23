import { Injectable, signal } from '@angular/core';

/**
 * Whether a page whose session ended stays as it is, until the owner signs in again or lets what was
 * typed go. Meanwhile nothing is emptied and nothing navigates.
 */
@Injectable({ providedIn: 'root' })
export class PageHold {
  private readonly held = signal(false);

  private hasSomethingToKeep: () => boolean = () => false;

  readonly isHeld = this.held.asReadonly();

  private readonly refusals = signal(0);

  /** Rises with every change that was not sent because the page is held. */
  readonly refusedSaves = this.refusals.asReadonly();

  refuseSave(): void {
    this.refusals.update((count) => count + 1);
  }

  keepWhen(check: () => boolean): void {
    this.hasSomethingToKeep = check;
  }

  /** At the moment a session ends, before anything reacts to that. True when the page stays. */
  holdIfNeeded(): boolean {
    if (!this.held() && this.hasSomethingToKeep()) {
      this.held.set(true);
    }

    return this.held();
  }

  release(): void {
    this.held.set(false);
  }
}
