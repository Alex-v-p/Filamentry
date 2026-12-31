/**
 * Whether the status of the printer still counts, and what it said last. The headline alone can't
 * tell: an ended print keeps its headline when the printer is off (D6, "Printer page per state").
 */
import { parseInstant } from '../../../core/format/instant';
import { TELEMETRY_THRESHOLDS } from '../../../core/live/reading';
import type { PrinterPageData } from './page-types';

/** When the printer last sent a status. */
export function statusReceivedAt(page: PrinterPageData): string | null {
  return page.printer?.status.observed_at ?? page.last_known?.received_at ?? null;
}

/**
 * The server decides this at the moment of its answer; the browser only makes it worse as the
 * answer gets older. A status with an unknown code is a status all the same.
 */
export function isStatusLost(page: PrinterPageData, nowMs: number): boolean {
  const { printer } = page;

  // Not watching and never heard from have their own words.
  if (printer === null || printer.monitoring_paused || page.state === 'connecting') {
    return false;
  }

  if (!['fresh', 'unknown'].includes(printer.status.state)) {
    return true;
  }

  const receivedAt = parseInstant(statusReceivedAt(page));

  return receivedAt !== null && (nowMs - receivedAt) / 1000 > TELEMETRY_THRESHOLDS.staleAfterS;
}

export interface LastReadings {
  receivedAt: string;

  /** The printer's own code, such as `printing`. */
  status: string | null;

  progressPct: number | null;

  finishAt: string | null;

  nozzleC: number | null;

  bedC: number | null;
}

/**
 * The last values, to stand apart with their time. The server gives them once the status is lost.
 * When the app went away before that, the last answer itself has them.
 */
export function lastReadings(page: PrinterPageData): LastReadings | null {
  const { printer } = page;
  const status = printer?.status.value ?? printer?.last_known?.status ?? null;

  if (page.last_known) {
    return {
      receivedAt: page.last_known.received_at,
      status,
      progressPct: page.last_known.progress_pct,
      finishAt: page.last_known.finish_at,
      nozzleC: page.last_known.nozzle_c,
      bedC: page.last_known.bed_c,
    };
  }

  const receivedAt = printer?.status.observed_at;

  if (!printer || !receivedAt) {
    return null;
  }

  return {
    receivedAt,
    status,
    progressPct: page.progress_pct,
    finishAt: printer.printer_eta_at,
    nozzleC: printer.nozzle_c.value ?? null,
    bedC: printer.bed_c.value ?? null,
  };
}
