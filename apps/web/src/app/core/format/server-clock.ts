import { Injectable, signal } from '@angular/core';

/** The `Date` header cuts off the fraction, so the server's time is up to this much later. */
const DATE_PRECISION_MS = 1000;

/** How far this device's clock is from the server's, so that server time decides age. */
@Injectable({ providedIn: 'root' })
export class ServerClock {
  private readonly offset = signal(0);

  /** Add to `Date.now()` to get the server's time. */
  readonly offsetMs = this.offset.asReadonly();

  /**
   * Takes the `Date` header of an answer that has just arrived, never of a cached one, and when
   * its request was sent.
   */
  observe(dateHeader: string | null, sentAtMs: number): void {
    const serverMs = Date.parse(dateHeader ?? '');

    if (Number.isNaN(serverMs)) {
      return;
    }

    // The server stamped the header at some moment between sending and arrival. A slow answer
    // widens this range, and must not be mistaken for a wrong clock.
    const lowest = serverMs - Date.now();
    const highest = serverMs + DATE_PRECISION_MS - sentAtMs;

    // Outside the range around zero, the higher bound gives the higher age: better stale than
    // falsely live.
    this.offset.set(lowest <= 0 && highest >= 0 ? 0 : highest);
  }
}
