/** What the header says about the printer, read from what the API stored about it. */
import type { components } from '../api/generated/api';
import { parseInstant } from '../format/instant';
import type { LastPrint, PrinterSnapshot } from './printer-status';

export type PrinterView = components['schemas']['PrinterView'];

export type AttemptView = components['schemas']['AttemptView'];

type AlertView = components['schemas']['AlertView'];

/** An end is seen when the first report after it follows this closely on the last one before it. */
const SEEN_END_WITHIN_MS = 30_000;

/** A print logged while the status was on its way ends a moment after the printer's `now`. */
const CLOCK_TOLERANCE_MS = 60_000;

const LAST_PRINT_RESULTS: Partial<Record<AttemptView['state'], LastPrint['result']>> = {
  succeeded: 'finished',
  failed: 'failed',
  cancelled: 'cancelled',
  ended_unknown: 'unknown',
};

/**
 * The printer the header speaks about; null when none is set up. The API keeps the row of a
 * printer that was removed from the settings, with `configured` off (docs/design/D9.md).
 *
 * ASSUMPTION(header-printer): D0 has one place for one printer. A real one goes before a replay,
 * then the one that can tell the most.
 */
export function choosePrinter(printers: readonly PrinterView[]): PrinterView | null {
  const rank = (printer: PrinterView) => [
    Number(!printer.simulated),
    Object.values(printer.capabilities).filter((support) => support !== 'unsupported').length,
  ];
  const compare = (first: PrinterView, second: PrinterView) => {
    const ranks = rank(second);

    return (
      rank(first)
        .map((value, index) => ranks[index] - value)
        .find((difference) => difference !== 0) ?? first.id.localeCompare(second.id)
    );
  };

  return printers.filter((printer) => printer.configured).sort(compare)[0] ?? null;
}

/** Whether a print is under way, so that the last one has nothing to add. */
export function isPrintUnderWay(printer: PrinterView): boolean {
  const { state, value } = printer.status;

  return state === 'fresh' && ['preparing', 'printing', 'paused'].includes(value ?? '');
}

/**
 * The newest ended print, from the newest records of one printer. Imported history is no news.
 *
 * `printerNow` is the printer's clock: an end that lies after it was timed by another one (a
 * print logged by hand for a recording gets today's date), so it can't be compared.
 */
export function newestEnded(
  attempts: readonly AttemptView[],
  printerNow: string,
): AttemptView | null {
  const latest = parseInstant(printerNow)! + CLOCK_TOLERANCE_MS;
  const at = (attempt: AttemptView) => parseInstant(endOf(attempt))!;
  const ended = attempts.filter(
    (attempt) =>
      attempt.origin !== 'imported' &&
      LAST_PRINT_RESULTS[attempt.state] !== undefined &&
      endOf(attempt) !== null &&
      at(attempt) <= latest,
  );

  return ended.sort((first, second) => at(second) - at(first))[0] ?? null;
}

/**
 * A failure is handled once none of its alerts counts as new. The end of a print and its alert are
 * written together, so without an alert there is none to wait for: the printer never reported the
 * failure, the owner said so.
 */
export function isFailureHandled(attempt: AttemptView, alerts: readonly AlertView[]): boolean {
  if (attempt.origin === 'manual') {
    return true;
  }

  return alerts
    .filter((alert) => alert.category === 'printer_failure')
    .every((alert) => !alert.is_new);
}

export function lastPrintOf(attempt: AttemptView, isHandled: boolean): LastPrint {
  const { ended_after: endedAfter, ended_by: endedBy } = attempt;
  const gapMs =
    endedAfter && endedBy ? parseInstant(endedBy)! - parseInstant(endedAfter)! : Infinity;

  return {
    result: LAST_PRINT_RESULTS[attempt.state]!,
    endedAt: endOf(attempt)!,
    name: attempt.label,
    endSeen: gapMs <= SEEN_END_WITHIN_MS,
    alertHandled: isHandled,
  };
}

/**
 * `receivedAtMs` is this device's time when the answer came. A status that says a print is over,
 * with no record of it, still shows: a failure never turns into "Idle".
 */
export function snapshotOf(
  printer: PrinterView,
  lastPrint: LastPrint | null,
  receivedAtMs: number,
): PrinterSnapshot {
  const { status, progress_pct: progress, remaining_s: remaining } = printer;
  const isCurrent = status.state === 'fresh';

  return {
    watchingPausedUntil: null,
    watchingPaused: printer.monitoring_paused,
    lastStatusAt: status.observed_at ?? null,
    hasFreeConnection: true,
    isOutdated: !isCurrent,
    clockOffsetMs: parseInstant(printer.now)! - receivedAtMs,
    state: stateOf(printer),
    percent: progress.state === 'fresh' ? (progress.value ?? null) : null,
    finishAt: remaining.state === 'fresh' ? printer.printer_eta_at : null,
    printName: printer.job_label,
    lastPrint: lastPrint ?? unrecordedEnd(printer),
  };
}

/** The last moment it was seen running for an unknown result, else when it was found to be over. */
function endOf(attempt: AttemptView): string | null {
  return attempt.state === 'ended_unknown'
    ? attempt.ended_after
    : (attempt.ended_by ?? attempt.ended_after);
}

function stateOf(printer: PrinterView): PrinterSnapshot['state'] {
  switch (printer.status.value) {
    case 'preparing':
      return 'preparing';

    case 'printing':
      return 'printing';

    case 'paused':
      return 'paused';

    case 'idle':
    case 'finished':
    case 'failed':
    case 'cancelled':
      return 'idle';

    default:
      // Also a status without a value: it is never read as idle.
      return 'unrecognised';
  }
}

function unrecordedEnd(printer: PrinterView): LastPrint | null {
  const { value, observed_at: observedAt } = printer.status;
  const isOver = value === 'finished' || value === 'failed' || value === 'cancelled';

  if (!isOver || !observedAt) {
    return null;
  }

  return {
    result: value,
    endedAt: observedAt,
    name: printer.job_label,
    endSeen: false,
    alertHandled: false,
  };
}
