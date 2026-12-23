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

export interface PrinterStatus {
  icon: IconName;

  title: string;

  detail: string | null;
}

export interface PrinterStatusInput {
  serverReachable: boolean;

  /** When the server last answered; used if the printer itself was never heard. */
  serverSeenAtMs: number | null;

  snapshot: PrinterSnapshot | null;

  nowMs: number;
}

export function printerStatus(input: PrinterStatusInput): PrinterStatus {
  const { snapshot, nowMs } = input;

  if (!input.serverReachable) {
    const seenAt = snapshot?.lastStatusAt ?? toIso(input.serverSeenAtMs);

    return statusUnknown(seenAt);
  }

  if (!snapshot) {
    return { icon: 'nolink', title: 'No printer connected', detail: 'set one up in Settings' };
  }

  const pausedUntil = parseInstant(snapshot.watchingPausedUntil);

  if (pausedUntil !== null && pausedUntil > nowMs) {
    const until = formatTime(snapshot.watchingPausedUntil);

    return { icon: 'clock', title: 'Not watching', detail: `paused until ${until}` };
  }

  const heardAt = parseInstant(snapshot.lastStatusAt);

  if (heardAt === null) {
    return { icon: 'printer', title: 'Connecting', detail: 'to the printer' };
  }

  if (nowMs - heardAt > STALE_AFTER_MS || !snapshot.hasFreeConnection) {
    return statusUnknown(snapshot.lastStatusAt);
  }

  return currentPrint(snapshot) ?? lastPrint(snapshot.lastPrint, nowMs);
}

function statusUnknown(seenAt: string | null): PrinterStatus {
  return {
    icon: 'q',
    title: 'Status unknown',
    detail: `last seen ${formatTime(seenAt) ?? 'unknown'}`,
  };
}

function currentPrint(snapshot: PrinterSnapshot): PrinterStatus | null {
  switch (snapshot.state) {
    case 'unrecognised':
      return { icon: 'q', title: 'State unknown', detail: 'code not recognised' };

    case 'preparing':
      return { icon: 'printer', title: 'Preparing', detail: snapshot.printName ?? 'name unknown' };

    case 'printing':
      return printing(snapshot);

    case 'paused':
      return { icon: 'warn', title: 'Paused', detail: 'needs you' };

    default:
      return null;
  }
}

function printing(snapshot: PrinterSnapshot): PrinterStatus {
  if (snapshot.percent === null) {
    return { icon: 'printer', title: 'Printing', detail: 'progress unknown' };
  }

  const finish = formatTime(snapshot.finishAt);

  return {
    icon: 'printer',
    title: `Printing, ${Math.floor(snapshot.percent)} %`,
    detail: finish ? `done about ${finish}` : 'finish time unknown',
  };
}

function lastPrint(print: LastPrint | null, nowMs: number): PrinterStatus {
  const endedAt = parseInstant(print?.endedAt);

  if (!print || endedAt === null) {
    return { icon: 'printer', title: 'Idle', detail: null };
  }

  const time = formatTime(print.endedAt);
  const name = print.name ?? 'name unknown';
  const isRecent = nowMs - endedAt < RESULT_SHOWN_FOR_MS;

  if (print.result === 'failed' && !print.alertHandled) {
    return { icon: 'warn', title: 'Print failed', detail: `at ${time}` };
  }

  if (isRecent && print.result === 'finished') {
    return { icon: 'check', title: `Finished ${time}`, detail: name };
  }

  if (isRecent && print.result === 'cancelled') {
    return { icon: 'minus', title: `Cancelled ${time}`, detail: name };
  }

  if (isRecent && print.result === 'unknown') {
    return { icon: 'q', title: 'Ended, result unknown', detail: `after ${time}` };
  }

  const isToday = localDay(print.endedAt) === localDay(toIso(nowMs));

  return {
    icon: 'printer',
    title: 'Idle',
    detail: `last print ended ${isToday ? time : weekdayDate(endedAt)}`,
  };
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
