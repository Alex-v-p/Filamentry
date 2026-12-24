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

  /** Stopgap: `sessionInterceptor` still calls this, and nothing has to happen any more. */
  refuseSave(): void {}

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
