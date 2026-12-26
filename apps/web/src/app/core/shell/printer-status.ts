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

  /**
   * False when the end happened while there was no contact: `endedAt` is then only when it was
   * found out, and the words say "before". Left out means it was seen.
   */
  endSeen?: boolean;

  /** The last status that was still printing. Missing until the API gives it. */
  lastPrintingAt?: string | null;

  /** The first status after it: idle, or another print. Missing until the API gives it. */
  firstAfterAt?: string | null;

  /** A failure stays on screen until its alert is handled. */
  alertHandled: boolean;
}

export interface PrinterSnapshot {
  watchingPausedUntil: string | null;

  /** Watching is paused and nobody said until when. */
  watchingPaused?: boolean;

  /** The server no longer calls the status fresh, whatever its age. */
  isOutdated?: boolean;

  /**
   * How far the printer's clock is from this device's, for the recording, which has its own.
   * Left out means the server's time.
   */
  clockOffsetMs?: number;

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

  /** The print's name when the second line shows it: it may be cut, so it is also a tooltip. */
  printName?: string;
}

export interface PrinterStatusInput {
  serverReachable: boolean;

  /** `null` while no printer is set up, `undefined` until that is known. */
  snapshot: PrinterSnapshot | null | undefined;

  nowMs: number;

  /** From before a reload, for when there is no snapshot. */
  lastSeenAt?: string | null;

  /**
   * The server's time, which a pause of watching is on; the recording has a clock of its own, and
   * `nowMs` follows that one. Left out means `nowMs`.
   */
  realNowMs?: number;
}

export function printerStatus(input: PrinterStatusInput): PrinterStatus {
  const { snapshot, nowMs, realNowMs = nowMs } = input;

  if (!input.serverReachable) {
    // Only what the printer itself sent counts, never when the server last answered.
    const seenAt = snapshot ? snapshot.lastStatusAt : (input.lastSeenAt ?? null);

    return statusUnknown(seenAt, nowMs);
  }

  if (snapshot === undefined) {
    return status('loading', 'printer', 'Loading', 'one moment');
  }

  if (snapshot === null) {
    // ASSUMPTION(printer-settings): they are part of Settings until they have their own address.
    return {
      ...status('no-printer', 'nolink', 'No printer connected', 'set one up in Settings'),
      link: '/settings',
    };
  }

  const pausedUntil = parseInstant(snapshot.watchingPausedUntil);

  if (pausedUntil !== null && pausedUntil > realNowMs) {
    const until = timeOrDate(snapshot.watchingPausedUntil, realNowMs);

    return status('active', 'camoff', 'Not watching', `paused until ${until}`);
  }

  if (snapshot.watchingPaused) {
    return status('active', 'camoff', 'Not watching', 'until you turn it on');
  }

  const heardAt = parseInstant(snapshot.lastStatusAt);

  if (heardAt === null) {
    return status('active', 'printer', 'Connecting', 'to the printer');
  }

  const isStale = nowMs - heardAt > STALE_AFTER_MS || snapshot.isOutdated === true;

  if (isStale || !snapshot.hasFreeConnection) {
    return statusUnknown(snapshot.lastStatusAt, nowMs);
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

function statusUnknown(seenAt: string | null, nowMs: number): PrinterStatus {
  const seen = timeOrDate(seenAt, nowMs);

  return status('unknown', 'q', 'Status unknown', seen && `last seen ${seen}`);
}

function currentPrint(snapshot: PrinterSnapshot): PrinterStatus | null {
  switch (snapshot.state) {
    case 'unrecognised':
      return status('unknown', 'q', 'State unknown', 'code not recognised');

    case 'preparing':
      return named(status('active', 'clock', 'Preparing', null), snapshot.printName);

    case 'printing':
      return printing(snapshot);

    case 'paused':
      return status('active', 'clock', 'Paused', 'needs you');

    default:
      return null;
  }
}

/** Puts the print's name on the second line. */
function named(base: PrinterStatus, name: string | null): PrinterStatus {
  return name === null
    ? { ...base, detail: 'name unknown' }
    : { ...base, detail: name, printName: name };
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

  const time = timeOrDate(print.endedAt, nowMs);
  const isSeen = print.endSeen ?? true;
  const isRecent = nowMs - endedAt < RESULT_SHOWN_FOR_MS;

  if (print.result === 'failed' && !print.alertHandled) {
    return status('active', 'warn', 'Print failed', `${endedWord(print, nowMs)} ${time}`);
  }

  if (isRecent && print.result === 'finished') {
    return isSeen
      ? named(status('active', 'check', `Finished ${time}`, null), print.name)
      : status('active', 'check', 'Finished', `before ${time}`);
  }

  if (isRecent && print.result === 'cancelled') {
    return isSeen
      ? named(status('active', 'x', `Cancelled ${time}`, null), print.name)
      : status('active', 'x', 'Cancelled', `before ${time}`);
  }

  if (isRecent && print.result === 'unknown') {
    return status('unknown', 'q', 'Ended, result unknown', `after ${time}`);
  }

  const ended = isSeen && print.result !== 'unknown' ? time : unseenEnd(print, nowMs);

  return status('idle', 'printer', 'Idle', ended && `last print ended ${ended}`);
}

/**
 * When a print ended that nobody saw ending: `"before 18:52"`, the moment the printer was first
 * seen after it. On another day only the day, or `"before Fri 16 Jan, 18:52"` when it can have been
 * an earlier day too. Null when that moment isn't known.
 */
function unseenEnd(print: LastPrint, nowMs: number): string | null {
  const isUnknown = print.result === 'unknown';

  // `endedAt` is one of the two moments, which one depends on the result.
  const lastPrintingAt = print.lastPrintingAt ?? (isUnknown ? print.endedAt : null);
  const firstAfterAt = print.firstAfterAt ?? (isUnknown ? null : print.endedAt);
  const seenAfter = timeOrDate(firstAfterAt, nowMs);

  if (seenAfter === null) {
    return null;
  }

  if (isSameDay(firstAfterAt, nowMs)) {
    return `before ${seenAfter}`;
  }

  const isCertainDay =
    lastPrintingAt !== null && localDay(lastPrintingAt) === localDay(firstAfterAt);

  return isCertainDay ? seenAfter : `before ${seenAfter}, ${formatTime(firstAfterAt)}`;
}

/** The word in front of the moment a failed print ended. */
function endedWord(print: LastPrint, nowMs: number): string {
  if (!(print.endSeen ?? true)) {
    return 'before';
  }

  return isSameDay(print.endedAt, nowMs) ? 'at' : 'on';
}

const WEEKDAY_DATE = new Intl.DateTimeFormat('en-GB', {
  timeZone: DISPLAY_TIME_ZONE,
  weekday: 'short',
  day: 'numeric',
  month: 'short',
});

/** `"18:36"` today, `"Fri 16 Jan"` on another day; null when there is no such moment. */
function timeOrDate(value: string | null, nowMs: number): string | null {
  const instant = parseInstant(value);

  if (instant === null) {
    return null;
  }

  if (isSameDay(value, nowMs)) {
    return formatTime(value);
  }

  const parts = Object.fromEntries(
    WEEKDAY_DATE.formatToParts(instant).map((part) => [part.type, part.value]),
  );

  return `${parts['weekday']} ${parts['day']} ${parts['month']}`;
}

function isSameDay(value: string | null, nowMs: number): boolean {
  return localDay(value) === localDay(new Date(nowMs).toISOString());
}
