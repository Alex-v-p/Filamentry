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

  return computed(() =>
    printerStatus({
      serverReachable: !connection.isOffline(),
      serverSeenAtMs: connection.loadedAt(),
      snapshot: source.snapshot(),
      nowMs: clock.now() + serverClock.offsetMs(),
    }),
  );
}
