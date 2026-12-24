import { Injectable, inject } from '@angular/core';

import { CLOCK_TOLERANCE_S } from '../../../core/format/age';
import { Clock } from '../../../core/format/clock';
import { parseInstant } from '../../../core/format/instant';
import { PRINTER_STATUS_SOURCE } from '../../../core/shell/shell-sources';

/**
 * By which clock a weighing has its age (D9, "Which clock"): sample data goes by the clock of the
 * printer source, which in the recorded demo is that of the recording. What the owner weighs, also
 * on a sample spool, has the real time.
 */
@Injectable({ providedIn: 'root' })
export class SampleClock {
  private readonly clock = inject(Clock);

  private readonly printer = inject(PRINTER_STATUS_SOURCE);

  /** "Now" for the age of `measuredAt` on a spool. */
  nowFor(isSample: boolean, measuredAt: string | null | undefined): number {
    const realNow = this.clock.now();
    const offsetMs =
      this.printer.snapshot()?.clockOffsetMs ?? this.printer.lastSeen?.()?.clockOffsetMs;
    const measured = parseInstant(measuredAt);

    if (!isSample || offsetMs === undefined || measured === null) {
      return realNow;
    }

    const sourceNow = realNow + offsetMs;

    // Later than the recording has come: the owner entered it, at the real time.
    return measured - sourceNow > CLOCK_TOLERANCE_S * 1000 ? realNow : sourceNow;
  }
}
