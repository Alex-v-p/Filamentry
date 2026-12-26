import { Signal, computed, inject } from '@angular/core';

import { Clock } from '../format/clock';
import { ServerClock } from '../format/server-clock';
import { Connection } from './connection';
import { PrinterStatus, printerStatus } from './printer-status';
import { PRINTER_STATUS_SOURCE } from './shell-sources';

/** The status that the header and the phone's library bar show. Call in an injection context. */
export function currentPrinterStatus(): Signal<PrinterStatus> {
  const source = inject(PRINTER_STATUS_SOURCE);
  const connection = inject(Connection);
  const clock = inject(Clock);
  const serverClock = inject(ServerClock);

  source.watch?.();

  return computed(() => {
    const snapshot = source.snapshot();
    const isUnanswered = source.isUnanswered?.() === true;

    const realNowMs = clock.now() + serverClock.offsetMs();
    const lastSeen = source.lastSeen?.();

    // Without a snapshot, as after a reload, the kept time is read on the clock kept with it.
    const clockOffsetMs = snapshot ? snapshot.clockOffsetMs : lastSeen?.clockOffsetMs;

    return printerStatus({
      serverReachable: !connection.isOffline() && !isUnanswered,
      snapshot,
      lastSeenAt: lastSeen?.at,
      nowMs: clockOffsetMs === undefined ? realNowMs : clock.now() + clockOffsetMs,
      realNowMs,
    });
  });
}
