import { Signal, computed, inject } from '@angular/core';

import { Clock } from '../../../core/format/clock';
import { ServerClock } from '../../../core/format/server-clock';
import { PRINTER_STATUS_SOURCE } from '../../../core/shell/shell-sources';

/**
 * "Now" of the planner (D5, "One clock per source"): the recording's clock while the recorded demo
 * is on, else the server's. In milliseconds since 1970.
 */
export function injectSourceNow(): Signal<number> {
  const clock = inject(Clock);
  const serverClock = inject(ServerClock);
  const printer = inject(PRINTER_STATUS_SOURCE);

  return computed(() => {
    const offsetMs =
      printer.snapshot()?.clockOffsetMs ??
      printer.lastSeen?.()?.clockOffsetMs ??
      serverClock.offsetMs();

    return clock.now() + offsetMs;
  });
}
