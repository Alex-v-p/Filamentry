import { Injectable, signal } from '@angular/core';

/**
 * Tells the list of dates to load again. A save without an answer can end after its dialog closed,
 * and by then the page may have been opened anew.
 */
@Injectable({ providedIn: 'root' })
export class DatesChanges {
  private readonly times = signal(0);

  readonly count = this.times.asReadonly();

  changed(): void {
    this.times.update((count) => count + 1);
  }
}
