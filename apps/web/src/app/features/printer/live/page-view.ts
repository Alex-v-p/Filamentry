/** Turns the answer of `GET /printer/page` into what the headline says and the text under it. */
import { localDay, parseInstant } from '../../../core/format/instant';
import { shownMinutes } from '../../../core/format/duration';
import type { PrinterPageData } from './page-types';
import { HeadlineFacts, HeadlineState, printHeadline } from './print-headline';
import { clockTime, printName } from './words';

const ENDED_STATES: readonly HeadlineState[] = ['failed', 'cancelled', 'finished', 'ended_unknown'];

/** What only a fresh status can say. An ended print stays ended without one. */
const NEEDS_STATUS: readonly HeadlineState[] = [
  'unknown_code',
  'preparing',
  'printing',
  'paused',
  'idle',
];

export interface Contact {
  isAppReached: boolean;

  isStatusLost: boolean;
}

export function headlineState(page: PrinterPageData, contact: Contact): HeadlineState {
  if (!contact.isAppReached) {
    return 'app_not_reached';
  }

  if (page.state === 'paused_by_owner') {
    return 'monitoring_paused';
  }

  const state = page.state === 'state_unknown' ? 'unknown_code' : page.state;
  // An end without its print is only what the printer shows at this moment.
  const needsStatus = isEndedState(state) ? page.headline === null : NEEDS_STATUS.includes(state);

  return needsStatus && contact.isStatusLost ? 'status_lost' : state;
}

export function isEndedState(state: HeadlineState): boolean {
  return ENDED_STATES.includes(state);
}

export function headlineFacts(
  page: PrinterPageData,
  state: HeadlineState,
  nowMs: number,
): HeadlineFacts {
  const print = page.headline;
  const remaining = page.printer?.remaining_s;

  return {
    state,
    progressPct: page.progress_pct,
    finishAt: remaining?.state === 'fresh' ? (page.printer?.printer_eta_at ?? null) : null,
    endedAt: print?.ended_by ?? print?.ended_after ?? page.last_end?.ended_by ?? null,
    isEndSeen: print?.end_seen ?? page.last_end?.is_seen ?? true,
    pausedUntil: page.watching_paused_until,
    nowMs,
  };
}

export function headlineText(facts: HeadlineFacts): string {
  return printHeadline(facts) ?? '';
}

/** When the last print ended, for the second line of "Idle". */
function idleText(page: PrinterPageData, nowMs: number): string {
  const end = page.last_end;
  const endedAt = end?.ended_by ?? end?.earliest_at ?? null;
  const today = localDay(new Date(nowMs).toISOString());

  if (endedAt === null || localDay(endedAt) !== today) {
    return 'Nothing printed yet today. The first print shows up here by itself.';
  }

  const when = end?.is_seen ? 'at' : 'before';

  return `The last print ended ${when} ${clockTime(endedAt)}.`;
}

/** What Filamentry knows about a print that it joined while it was already printing. */
function joinedText(page: PrinterPageData, nowMs: number): string | null {
  const startedAt = parseInstant(page.headline?.started_at);

  if (!page.headline?.joined_late || startedAt === null) {
    return null;
  }

  const minutes = shownMinutes(Math.max(0, (nowMs - startedAt) / 1000));

  return `Printing for at least ${minutes} min. Filamentry connected when it was already running, so the start time is unknown.`;
}

function unseenEndText(page: PrinterPageData): string | null {
  const print = page.headline;

  if (print === null || print.ended_after === null || print.ended_by === null) {
    return null;
  }

  return `${printName(print)} was printing at ${clockTime(print.ended_after)}. At ${clockTime(print.ended_by)} it had ended. It ended somewhere in between.`;
}

export interface StateTextInput {
  page: PrinterPageData;

  state: HeadlineState;

  nowMs: number;

  /** When the printer paused, as the alert about it says. */
  pausedAt: string | null;

  /** The next try for a printer without a free connection. */
  nextTryAt: string | null;
}

/** The sentence under the headline; null where the headline says it all. */
export function stateText(input: StateTextInput): string | null {
  const { page, state, nowMs } = input;

  switch (state) {
    case 'idle':
      return idleText(page, nowMs);

    case 'connecting':
      return 'First try, up to 30 s. Nothing is known about it yet.';

    case 'preparing':
      return [
        page.headline ? `${printName(page.headline)}.` : null,
        'The printer is heating up. No finish time yet.',
      ]
        .filter((part) => part !== null)
        .join(' ');

    case 'paused': {
      const percent = page.progress_pct;
      const at = percent === null ? '' : ` at ${Math.round(percent)} %`;
      const when = input.pausedAt === null ? '' : ` at ${clockTime(input.pausedAt)}`;

      return `The printer paused${at}${when}. It didn’t say why. Look at its screen, Filamentry can’t continue the print.`;
    }

    case 'printing':
      return joinedText(page, nowMs);

    case 'unknown_code':
      return 'The printer sent a code Filamentry doesn’t know. It’s saved in the diagnostic file.';

    case 'monitoring_paused':
      return 'You paused the app, not the printer. A print may be running.';

    case 'no_free_connection': {
      const next = parseInstant(input.nextTryAt);
      const wait =
        next === null ? '' : ` Next try in ${shownMinutes(Math.max(0, (next - nowMs) / 1000))} min`;
      const rhythm = wait === '' ? '' : `${wait}, then less often, so OrcaSlicer isn’t kept out.`;

      return `Other programs, like OrcaSlicer, use them all. Close one, or wait.${rhythm}`;
    }

    case 'ended_unknown':
      return unseenEndText(page);

    default:
      return null;
  }
}
