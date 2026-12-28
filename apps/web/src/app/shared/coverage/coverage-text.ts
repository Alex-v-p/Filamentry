/**
 * Every sentence of D7's table "What a percentage leaves out", from one `PrintCoverageOut`. The
 * same words on the Printer page, in the inbox and in answers. The server counts; nothing here
 * works out a number.
 */
import type { components } from '../../core/api/generated/api';
import { formatTime } from '../../core/format/instant';

export type PrintCoverage = components['schemas']['PrintCoverageOut'];

type Stretch = components['schemas']['CoverageStretch'];

type MissReason = components['schemas']['MissReason'];

export interface CoverageWords {
  /** "Checked 69 % of this print" */
  headline: string;

  /** "42 of 61 pictures"; null when there is nothing to count. */
  count: string | null;

  /** Pauses, what was not checked and why, and what is unknown. */
  lines: string[];
}

/** The reasons in D7's words. `detection_off` has a time, see `reasonWords`. */
const REASONS: Record<MissReason, string> = {
  no_frame: 'no camera picture',
  stale_frame: 'the picture was too old',
  frozen_frame: 'the picture was frozen',
  unsupported_picture: 'the answer couldn’t be used',
  model_unavailable: 'the model didn’t answer',
  model_timeout: 'the model answered too late',
  invalid_reply: 'the answer couldn’t be used',
  not_run: 'Filamentry wasn’t running',
  skipped: 'a newer picture came first',
  not_on_yet: 'detection wasn’t on yet',
  detection_off: 'detection is off',
  ai_off: 'AI was off',
  no_picture_model: 'no model that reads pictures',
  watching_paused: 'you paused watching',
  before_first_status: 'before Filamentry saw it',
  sample_ai_only: 'the sample AI only checks the recorded print',
};

/** Up to two pauses are named; from three they are added up. */
const PAUSES_NAMED = 2;

export function coverageWords(coverage: PrintCoverage): CoverageWords {
  return {
    headline: headline(coverage),
    count: count(coverage),
    lines: [
      ...pauseLines(coverage),
      ...notCheckedLines(coverage),
      ...unknownLines(coverage),
      ...seenLines(coverage),
    ],
  };
}

/** For a short row: "Checked 97 % while it printed, paused 2 h", or "Not checked". */
export function shortCoverageWords(coverage: PrintCoverage | null): string {
  if (!coverage || coverage.percent === null) {
    return 'Not checked';
  }

  const paused = coverage.pauses > 0 ? `, paused ${durationWords(coverage.paused_s)}` : '';

  return `${headline(coverage)}${paused}`;
}

/** "45 s", "10 min", "2 h 5 min". */
export function durationWords(seconds: number): string {
  if (seconds < 60) {
    return `${Math.round(seconds)} s`;
  }

  const minutes = Math.round(seconds / 60);
  const hours = Math.floor(minutes / 60);

  if (hours === 0) {
    return `${minutes} min`;
  }

  return minutes % 60 ? `${hours} h ${minutes % 60} min` : `${hours} h`;
}

function headline(coverage: PrintCoverage): string {
  const { percent, expected, claim } = coverage;

  if (percent === null) {
    // Never 0 %.
    return expected > 0 ? `Not checked, no picture of ${expected}` : 'Not checked';
  }

  const checked = `Checked ${percent} %`;

  switch (claim) {
    case 'of_print':
      return `${checked} of this print`;
    case 'while_it_printed':
      return `${checked} while it printed`;
    case 'so_far':
      return `${checked} so far`;
    case 'until_last_status':
      return `${checked} until ${formatTime(coverage.counted_until)}, the last status`;
    case 'since_first_status':
      return `${checked} since ${formatTime(coverage.stretches[0]?.began_at)}`;
  }
}

function count({ percent, checked, expected }: PrintCoverage): string | null {
  return percent === null ? null : `${checked} of ${expected} pictures`;
}

/** A pause that reaches the end of what is counted, while the print goes on. */
function isPausedNow(coverage: PrintCoverage): boolean {
  const last = coverage.stretches.at(-1);

  return (
    !coverage.end_known &&
    coverage.claim !== 'so_far' &&
    coverage.claim !== 'until_last_status' &&
    last?.kind === 'paused'
  );
}

function pauseLines(coverage: PrintCoverage): string[] {
  const pauses = coverage.stretches.filter((stretch) => stretch.kind === 'paused');

  if (pauses.length === 0) {
    return [];
  }

  if (coverage.pauses > PAUSES_NAMED) {
    return [`Paused ${coverage.pauses} times, ${durationWords(coverage.paused_s)} together`];
  }

  if (isPausedNow(coverage) && pauses.length === 1) {
    return [`Paused, not checked since ${formatTime(pauses[0].began_at)}`];
  }

  const named = pauses.map(fromTo).join(' and ');

  return [`Paused, not checked: ${named}, ${durationWords(coverage.paused_s)}`];
}

function fromTo({ began_at, ended_at }: Stretch): string {
  return `from ${formatTime(began_at)} to ${formatTime(ended_at)}`;
}

/** One line per reason, the most frequent first, as the server sorts them. */
function notCheckedLines(coverage: PrintCoverage): string[] {
  return coverage.missed.map(({ reason, count: missed }) => {
    const stretches = coverage.stretches.filter((stretch) => stretch.reason === reason);

    if (reason === 'detection_off' && stretches.length) {
      return `${missed}, detection is off since ${formatTime(stretches[0].began_at)}`;
    }

    const when = stretches.length === 1 ? ` ${fromTo(stretches[0])}` : '';

    return `${missed}, ${REASONS[reason]}${when}`;
  });
}

/** What nobody knows about the start or the end of the print. */
export function unknownLines(coverage: PrintCoverage): string[] {
  switch (coverage.claim) {
    case 'so_far':
      return ['The print may have ended.'];
    case 'until_last_status':
      return ['When it ended is unknown'];
    case 'since_first_status':
      return ['What came before is unknown.'];
    default:
      return [];
  }
}

/** Something reached the limit and was over before it made an alert; null when nothing did. */
export function tooShortText({ reached_without_alert: reached }: PrintCoverage): string | null {
  if (reached === 0) {
    return null;
  }

  const pictures = reached === 1 ? '1 picture' : `${reached} pictures`;

  return `Something in ${pictures}, too short for an alert.`;
}

function seenLines(coverage: PrintCoverage): string[] {
  const tooShort = tooShortText(coverage);

  if (tooShort) {
    return [tooShort];
  }

  return coverage.nothing_seen ? ['Nothing seen'] : [];
}
