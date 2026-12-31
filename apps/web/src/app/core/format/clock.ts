import { DOCUMENT } from '@angular/common';
import { DestroyRef, Injectable, inject, signal } from '@angular/core';

/** One shared second hand, so that every age on screen moves together. */
@Injectable({ providedIn: 'root' })
export class Clock {
  private readonly time = signal(Date.now());

  /** Milliseconds since 1970, updated every second. */
  readonly now = this.time.asReadonly();

  constructor() {
    const document = inject(DOCUMENT);
    const tick = () => this.time.set(Date.now());
    const timer = setInterval(tick, 1000);

    // Timers of a hidden tab are throttled, so catch up as soon as it is shown.
    document.addEventListener('visibilitychange', tick);

    inject(DestroyRef).onDestroy(() => {
      clearInterval(timer);
      document.removeEventListener('visibilitychange', tick);
    });
  }
}
