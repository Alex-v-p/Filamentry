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

    return printerStatus({
      serverReachable: !connection.isOffline() && !isUnanswered,
      snapshot,
      lastSeenAt: source.lastSeenAt?.(),
      nowMs:
        snapshot?.clockOffsetMs === undefined ? realNowMs : clock.now() + snapshot.clockOffsetMs,
      realNowMs,
    });
  });
}
