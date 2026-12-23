import { Injectable, signal } from '@angular/core';

/** The header has whole seconds, so smaller differences say nothing. */
const MIN_OFFSET_MS = 2000;

/** How far this device's clock is from the server's, so that server time decides age. */
@Injectable({ providedIn: 'root' })
export class ServerClock {
  private readonly offset = signal(0);

  /** Add to `Date.now()` to get the server's time. */
  readonly offsetMs = this.offset.asReadonly();

  /** Takes the `Date` header of an answer that has just arrived, never of a cached one. */
  observe(dateHeader: string | null): void {
    const serverMs = Date.parse(dateHeader ?? '');

    if (Number.isNaN(serverMs)) {
      return;
    }

    // The header cuts off the fraction, so on average half a second is missing.
    const difference = serverMs + 500 - Date.now();

    if (Math.abs(difference) < MIN_OFFSET_MS) {
      this.offset.set(0);
    } else if (Math.abs(difference - this.offset()) >= 1000) {
      this.offset.set(difference);
    }
  }
}
