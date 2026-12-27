import { Injectable, signal } from '@angular/core';

/**
 * Tells every list of projects on screen to read again. An Undo in a toast can come after another
 * page was opened, so the change isn't told to the page that asked for it.
 */
@Injectable({ providedIn: 'root' })
export class ProjectChanges {
  private readonly count = signal(0);

  /** Raised by every change. */
  readonly latest = this.count.asReadonly();

  changed(): void {
    this.count.update((count) => count + 1);
  }
}
