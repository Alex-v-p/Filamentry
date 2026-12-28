/**
 * The table of states and headlines of the Printer page (D6, "What the Printer page shows per
 * state"): facts in, words out. One print uses it too.
 */
import { formatTime, localDay, parseInstant } from '../../../core/format/instant';

export type HeadlineState =
  | 'app_not_reached'
  | 'no_printer'
  | 'monitoring_paused'
  | 'connecting'
  | 'demo_unavailable'
  | 'no_free_connection'
  | 'status_lost'
  | 'unknown_code'
  | 'preparing'
  | 'printing'
  | 'paused'
  | 'failed'
  | 'cancelled'
  | 'finished'
  | 'ended_unknown'
  | 'idle';

export interface HeadlineFacts {
  state: HeadlineState;

  /** Null when the printer doesn't say. */
  progressPct: number | null;

  /** The printer's own finish time. */
  finishAt: string | null;

  /** When it ended, or the first report after it when nobody saw the end. */
  endedAt: string | null;

  isEndSeen: boolean;

  /** Monitoring is paused until then; null while it is paused until turned on. */
  pausedUntil: string | null;

  /** "Now" on the printer's clock, to say the day of a moment that is far off. */
  nowMs?: number;
}

const DAY_MS = 86_400_000;

const WEEKDAY_DATE = new Intl.DateTimeFormat('en-GB', {
  timeZone: 'Europe/Brussels',
  weekday: 'short',
  day: 'numeric',
  month: 'short',
});

/** `"19:01"`, with the day for a finish more than 24 hours away. */
export function finishText(finishAt: string, nowMs: number | undefined): string {
  const finish = parseInstant(finishAt);

  if (finish === null || nowMs === undefined || finish - nowMs <= DAY_MS) {
    return formatTime(finishAt) ?? 'Unknown';
  }

  const parts = Object.fromEntries(
    WEEKDAY_DATE.formatToParts(finish).map((part) => [part.type, part.value]),
  );

  return `${parts['weekday']} ${parts['day']} ${parts['month']}, ${formatTime(finishAt)}`;
}

function pausedText(pausedUntil: string | null, nowMs: number | undefined): string {
  const time = formatTime(pausedUntil);

  if (time === null) {
    return 'Monitoring is paused until you turn it on';
  }

  const isAnotherDay =
    nowMs !== undefined && localDay(pausedUntil) !== localDay(new Date(nowMs).toISOString());

  return `Monitoring is paused until ${isAnotherDay ? `tomorrow, ${time}` : time}`;
}

/** "Failed at 51 %", "Failed at 18:36", or "Failed before 18:36" when nobody saw the end. */
function stoppedText(word: 'Failed' | 'Cancelled', facts: HeadlineFacts): string {
  if (facts.progressPct !== null) {
    return `${word} at ${Math.round(facts.progressPct)} %`;
  }

  const time = formatTime(facts.endedAt);

  if (time === null) {
    return word;
  }

  return `${word} ${facts.isEndSeen ? 'at' : 'before'} ${time}`;
}

function finishedText(facts: HeadlineFacts): string {
  const time = formatTime(facts.endedAt);

  if (time === null) {
    return 'Finished';
  }

  return `Finished ${facts.isEndSeen ? 'at' : 'before'} ${time}`;
}

export function printHeadline(facts: HeadlineFacts): string | null {
  switch (facts.state) {
    case 'app_not_reached':
    case 'status_lost':
      return 'Status unknown';

    case 'no_printer':
      return 'No printer connected';

    case 'monitoring_paused':
      return pausedText(facts.pausedUntil, facts.nowMs);

    case 'connecting':
      return 'Connecting to the printer';

    case 'demo_unavailable':
      return 'The simulated printer isn’t running';

    case 'no_free_connection':
      return 'The printer has no free connection';

    case 'unknown_code':
      return 'State unknown';

    case 'preparing':
      return 'Getting ready to print';

    case 'printing':
      return facts.finishAt === null
        ? 'Printing'
        : `Done about ${finishText(facts.finishAt, facts.nowMs)}`;

    case 'paused':
      return 'Paused, needs you';

    case 'failed':
      return stoppedText('Failed', facts);

    case 'cancelled':
      return stoppedText('Cancelled', facts);

    case 'finished':
      return finishedText(facts);

    case 'ended_unknown':
      return 'Ended, result unknown';

    case 'idle':
      return 'Idle';
  }
}
