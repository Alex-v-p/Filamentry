/** The two lines of the printer status: docs/design/D0.md, "Shell", first one that applies. */
import { DISPLAY_TIME_ZONE, formatTime, localDay, parseInstant } from '../format/instant';
import type { IconName } from '../../shared/ui/icon/icons';

const STALE_AFTER_MS = 30_000;

const RESULT_SHOWN_FOR_MS = 3_600_000;

export interface LastPrint {
  result: 'finished' | 'failed' | 'cancelled' | 'unknown';

  /** When it ended; for an unknown result, the last moment it was seen running. */
  endedAt: string;

  name: string | null;

  /** A failure stays on screen until its alert is handled. */
  alertHandled: boolean;
}

export interface PrinterSnapshot {
  watchingPausedUntil: string | null;

  /** `null` while nothing was received yet. */
  lastStatusAt: string | null;

  hasFreeConnection: boolean;

  state: 'idle' | 'preparing' | 'printing' | 'paused' | 'unrecognised';

  percent: number | null;

  finishAt: string | null;

  printName: string | null;

  lastPrint: LastPrint | null;
}

/**
 * - `loading`: nothing is known yet (board G61.9); title and detail are empty.
 * - `unknown`: shown in amber, the only colour of the status (board P15.4).
 * - `no-printer` and `idle`: no bar on the phone.
 */
export type PrinterStatusKind = 'loading' | 'unknown' | 'no-printer' | 'idle' | 'active';

export interface PrinterStatus {
  kind: PrinterStatusKind;

  /** Where a click on the status goes. */
  link: string;

  icon: IconName;

  title: string;

  detail: string | null;
}

export interface PrinterStatusInput {
  serverReachable: boolean;

  /** When the server last answered; used if the printer itself was never heard. */
  serverSeenAtMs: number | null;

  /** `null` while no printer is set up, `undefined` until that is known. */
  snapshot: PrinterSnapshot | null | undefined;

  nowMs: number;
}

export function printerStatus(input: PrinterStatusInput): PrinterStatus {
  const { snapshot, nowMs } = input;

  if (!input.serverReachable) {
    const seenAt = snapshot?.lastStatusAt ?? toIso(input.serverSeenAtMs);

    return statusUnknown(seenAt);
  }

  if (snapshot === undefined) {
    return status('loading', 'printer', '', null);
  }

  if (snapshot === null) {
    // ASSUMPTION(printer-settings): they are part of Settings until they have their own address.
    return {
      ...status('no-printer', 'nolink', 'No printer connected', 'set one up in Settings'),
      link: '/settings',
    };
  }

  const pausedUntil = parseInstant(snapshot.watchingPausedUntil);

  if (pausedUntil !== null && pausedUntil > nowMs) {
    const until = formatTime(snapshot.watchingPausedUntil);

    return status('active', 'camoff', 'Not watching', `paused until ${until}`);
  }

  const heardAt = parseInstant(snapshot.lastStatusAt);

  if (heardAt === null) {
    return status('active', 'printer', 'Connecting', 'to the printer');
  }

  if (nowMs - heardAt > STALE_AFTER_MS || !snapshot.hasFreeConnection) {
    return statusUnknown(snapshot.lastStatusAt);
  }

  return currentPrint(snapshot) ?? lastPrint(snapshot.lastPrint, nowMs);
}

function status(
  kind: PrinterStatusKind,
  icon: IconName,
  title: string,
  detail: string | null,
): PrinterStatus {
  return { kind, link: '/printer', icon, title, detail };
}

function statusUnknown(seenAt: string | null): PrinterStatus {
  return status('unknown', 'q', 'Status unknown', `last seen ${formatTime(seenAt) ?? 'unknown'}`);
}

function currentPrint(snapshot: PrinterSnapshot): PrinterStatus | null {
  switch (snapshot.state) {
    case 'unrecognised':
      return status('unknown', 'q', 'State unknown', 'code not recognised');

    case 'preparing':
      return status('active', 'clock', 'Preparing', snapshot.printName ?? 'name unknown');

    case 'printing':
      return printing(snapshot);

    case 'paused':
      return status('active', 'clock', 'Paused', 'needs you');

    default:
      return null;
  }
}

function printing(snapshot: PrinterSnapshot): PrinterStatus {
  if (snapshot.percent === null) {
    return status('active', 'printer', 'Printing', 'progress unknown');
  }

  const finish = formatTime(snapshot.finishAt);

  return status(
    'active',
    'printer',
    `Printing, ${Math.floor(snapshot.percent)} %`,
    finish ? `done about ${finish}` : 'finish time unknown',
  );
}

function lastPrint(print: LastPrint | null, nowMs: number): PrinterStatus {
  const endedAt = parseInstant(print?.endedAt);

  if (!print || endedAt === null) {
    return status('idle', 'printer', 'Idle', null);
  }

  const time = formatTime(print.endedAt);
  const name = print.name ?? 'name unknown';
  const isRecent = nowMs - endedAt < RESULT_SHOWN_FOR_MS;

  if (print.result === 'failed' && !print.alertHandled) {
    return status('active', 'warn', 'Print failed', `at ${time}`);
  }

  if (isRecent && print.result === 'finished') {
    return status('active', 'check', `Finished ${time}`, name);
  }

  if (isRecent && print.result === 'cancelled') {
    return status('active', 'x', `Cancelled ${time}`, name);
  }

  if (isRecent && print.result === 'unknown') {
    return status('unknown', 'q', 'Ended, result unknown', `after ${time}`);
  }

  const isToday = localDay(print.endedAt) === localDay(toIso(nowMs));

  return status(
    'idle',
    'printer',
    'Idle',
    `last print ended ${isToday ? time : weekdayDate(endedAt)}`,
  );
}

const WEEKDAY_DATE = new Intl.DateTimeFormat('en-GB', {
  timeZone: DISPLAY_TIME_ZONE,
  weekday: 'short',
  day: 'numeric',
  month: 'short',
});

/** `"Fri 16 Jan"` */
function weekdayDate(milliseconds: number): string {
  const parts = Object.fromEntries(
    WEEKDAY_DATE.formatToParts(milliseconds).map((part) => [part.type, part.value]),
  );

  return `${parts['weekday']} ${parts['day']} ${parts['month']}`;
}

function toIso(milliseconds: number | null): string | null {
  return milliseconds === null ? null : new Date(milliseconds).toISOString();
}
